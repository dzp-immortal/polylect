//! Session fixture for the TUI (T24).
//!
//! A fixture is a plain JSON file: one session with a few attempts and
//! the expected diagnosis. It is the same file the TUI renders in
//! `--fixture` mode and the same PCM the Android app replays, so the
//! cross-platform "same PCM, same verdict" gate (PR20) has one source
//! of truth.

use engine::scoring::DiagnosisCode;

/// One syllable span inside an attempt, in seconds.
#[derive(Debug, Clone, PartialEq)]
pub struct Segment {
    /// Start time in seconds.
    pub start: f64,
    /// End time in seconds.
    pub end: f64,
    /// Whether the segment is voiced.
    pub voiced: bool,
}

/// One attempt in the fixture session.
#[derive(Debug, Clone, PartialEq)]
pub struct FixtureAttempt {
    /// Attempt id, unique in the session.
    pub id: String,
    /// Skill the attempt exercises.
    pub skill: String,
    /// Target the learner is asked to say.
    pub target: String,
    /// The expected diagnosis, exactly as the engine should produce it.
    pub expected: DiagnosisCode,
    /// Pitch points in semitones, `2 * syllables`.
    pub observed: Vec<f64>,
    /// Segment boundaries.
    pub segments: Vec<Segment>,
    /// Energy envelope, one value per 10 ms.
    pub energy: Vec<f64>,
}

/// One fixture session.
#[derive(Debug, Clone, PartialEq)]
pub struct FixtureSession {
    /// Session id.
    pub id: String,
    /// Content version the fixture was recorded against.
    pub content_version: String,
    /// Attempts in display order.
    pub attempts: Vec<FixtureAttempt>,
}

/// Why a fixture failed to load.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum FixtureError {
    /// A JSON field is missing or malformed.
    BadJson(String),
    /// An attempt has no segments.
    NoSegments(String),
    /// An attempt's observed curve length is not `2 * segments`.
    BadCurve(String),
    /// An attempt's expected code is not one of the seven.
    BadCode(String),
    /// Attempt ids repeat.
    DuplicateId(String),
}

impl std::fmt::Display for FixtureError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::BadJson(reason) => write!(formatter, "bad fixture json: {reason}"),
            Self::NoSegments(id) => write!(formatter, "{id}: no segments"),
            Self::BadCurve(id) => write!(formatter, "{id}: observed length != 2 * segments"),
            Self::BadCode(id) => write!(formatter, "{id}: unknown diagnosis code"),
            Self::DuplicateId(id) => write!(formatter, "duplicate attempt id: {id}"),
        }
    }
}

impl std::error::Error for FixtureError {}

/// Parse a diagnosis code from its stable name.
#[must_use]
pub fn code_from_name(name: &str) -> Option<DiagnosisCode> {
    DiagnosisCode::ALL
        .iter()
        .copied()
        .find(|code| code.to_string() == name)
}

fn parse_code(attempt: &str, name: &str) -> Result<DiagnosisCode, FixtureError> {
    code_from_name(name).ok_or_else(|| FixtureError::BadCode(attempt.to_owned()))
}

/// A minimal JSON reader for the fixture shape.
///
/// The app crate deliberately has no serde dependency for now: the
/// fixture is a fixed, flat shape and a hand-written parser keeps the
/// dependency list small (HC-6 has no opinion, but every dependency is
/// something to audit). The parser is strict: it rejects anything that
/// is not exactly the documented shape.
mod json {
    /// A parsed JSON value.
    #[derive(Debug, Clone, PartialEq)]
    pub enum Value {
        /// `null`.
        Null,
        /// `true` / `false`.
        Bool(bool),
        /// A number.
        Number(f64),
        /// A string.
        String(String),
        /// An array.
        Array(Vec<Value>),
        /// An object, key order preserved.
        Object(Vec<(String, Value)>),
    }

    impl Value {
        /// Object lookup by key.
        pub fn get(&self, key: &str) -> Option<&Self> {
            match self {
                Self::Object(pairs) => pairs
                    .iter()
                    .find(|(name, _)| name == key)
                    .map(|(_, value)| value),
                _ => None,
            }
        }

        /// String accessor.
        pub fn as_str(&self) -> Option<&str> {
            match self {
                Self::String(text) => Some(text),
                _ => None,
            }
        }

        /// Number accessor.
        pub fn as_f64(&self) -> Option<f64> {
            match self {
                Self::Number(value) => Some(*value),
                _ => None,
            }
        }

        /// Bool accessor.
        pub fn as_bool(&self) -> Option<bool> {
            match self {
                Self::Bool(value) => Some(*value),
                _ => None,
            }
        }

        /// Array accessor.
        pub fn as_array(&self) -> Option<&[Self]> {
            match self {
                Self::Array(items) => Some(items),
                _ => None,
            }
        }
    }

    struct Parser<'a> {
        bytes: &'a [u8],
        pos: usize,
    }

    impl<'a> Parser<'a> {
        fn new(text: &'a str) -> Self {
            Self {
                bytes: text.as_bytes(),
                pos: 0,
            }
        }

        fn peek(&self) -> Option<u8> {
            self.bytes.get(self.pos).copied()
        }

        fn bump(&mut self) -> Option<u8> {
            let byte = self.peek()?;
            self.pos += 1;
            Some(byte)
        }

        fn skip_ws(&mut self) {
            while let Some(byte) = self.peek() {
                if byte.is_ascii_whitespace() {
                    self.pos += 1;
                } else {
                    break;
                }
            }
        }

        fn expect(&mut self, byte: u8) -> Result<(), String> {
            if self.bump() == Some(byte) {
                Ok(())
            } else {
                Err(format!("expected {:?} at {}", byte as char, self.pos))
            }
        }

        fn value(&mut self) -> Result<Value, String> {
            self.skip_ws();
            match self.peek() {
                Some(b'{') => self.object(),
                Some(b'[') => self.array(),
                Some(b'"') => self.string().map(Value::String),
                Some(b't') => self.literal("true", Value::Bool(true)),
                Some(b'f') => self.literal("false", Value::Bool(false)),
                Some(b'n') => self.literal("null", Value::Null),
                Some(_) => self.number(),
                None => Err("unexpected end of input".to_owned()),
            }
        }

        fn literal(&mut self, text: &str, value: Value) -> Result<Value, String> {
            if self.bytes[self.pos..].starts_with(text.as_bytes()) {
                self.pos += text.len();
                Ok(value)
            } else {
                Err(format!("expected {text} at {}", self.pos))
            }
        }

        fn number(&mut self) -> Result<Value, String> {
            let start = self.pos;
            while let Some(byte) = self.peek() {
                if byte.is_ascii_digit() || matches!(byte, b'-' | b'+' | b'.' | b'e' | b'E') {
                    self.pos += 1;
                } else {
                    break;
                }
            }
            let text = std::str::from_utf8(&self.bytes[start..self.pos])
                .map_err(|_| "bad utf-8 in number".to_owned())?;
            text.parse::<f64>()
                .map(Value::Number)
                .map_err(|_| format!("bad number {text:?} at {start}"))
        }

        fn string(&mut self) -> Result<String, String> {
            self.expect(b'"')?;
            let mut out: Vec<u8> = Vec::new();
            loop {
                let byte = self
                    .bump()
                    .ok_or_else(|| "unterminated string".to_owned())?;
                match byte {
                    b'"' => {
                        return String::from_utf8(out)
                            .map_err(|_| "bad utf-8 in string".to_owned());
                    }
                    b'\\' => {
                        let escaped = self.bump().ok_or_else(|| "bad escape".to_owned())?;
                        match escaped {
                            b'"' => out.push(b'"'),
                            b'\\' => out.push(b'\\'),
                            b'/' => out.push(b'/'),
                            b'n' => out.push(b'\n'),
                            b't' => out.push(b'\t'),
                            b'r' => out.push(b'\r'),
                            b'b' => out.push(0x08),
                            b'f' => out.push(0x0c),
                            b'u' => {
                                let mut code = 0u32;
                                for _ in 0..4 {
                                    let digit =
                                        (self.bump().ok_or_else(|| "short \\u escape".to_owned())?
                                            as char)
                                            .to_digit(16)
                                            .ok_or_else(|| "bad \\u escape".to_owned())?;
                                    code = code * 16 + digit;
                                }
                                let character = char::from_u32(code)
                                    .ok_or_else(|| "bad code point".to_owned())?;
                                let mut buffer = [0u8; 4];
                                out.extend_from_slice(
                                    character.encode_utf8(&mut buffer).as_bytes(),
                                );
                            }
                            other => {
                                return Err(format!("bad escape \\{}", other as char));
                            }
                        }
                    }
                    _ => out.push(byte),
                }
            }
        }

        fn array(&mut self) -> Result<Value, String> {
            self.expect(b'[')?;
            let mut items = Vec::new();
            self.skip_ws();
            if self.peek() == Some(b']') {
                self.pos += 1;
                return Ok(Value::Array(items));
            }
            loop {
                items.push(self.value()?);
                self.skip_ws();
                match self.bump() {
                    Some(b',') => {}
                    Some(b']') => return Ok(Value::Array(items)),
                    _ => return Err("expected , or ]".to_owned()),
                }
            }
        }

        fn object(&mut self) -> Result<Value, String> {
            self.expect(b'{')?;
            let mut pairs = Vec::new();
            self.skip_ws();
            if self.peek() == Some(b'}') {
                self.pos += 1;
                return Ok(Value::Object(pairs));
            }
            loop {
                self.skip_ws();
                let key = self.string()?;
                self.skip_ws();
                self.expect(b':')?;
                let value = self.value()?;
                pairs.push((key, value));
                self.skip_ws();
                match self.bump() {
                    Some(b',') => {}
                    Some(b'}') => return Ok(Value::Object(pairs)),
                    _ => return Err("expected , or }".to_owned()),
                }
            }
        }
    }

    /// Parse a complete JSON document.
    pub fn parse(text: &str) -> Result<Value, String> {
        let mut parser = Parser::new(text);
        let value = parser.value()?;
        parser.skip_ws();
        if parser.pos != parser.bytes.len() {
            return Err(format!("trailing input at {}", parser.pos));
        }
        Ok(value)
    }
}

fn required_string(object: &json::Value, key: &str, id: &str) -> Result<String, FixtureError> {
    object
        .get(key)
        .and_then(json::Value::as_str)
        .map(str::to_owned)
        .ok_or_else(|| FixtureError::BadJson(format!("{id}: missing string {key}")))
}

fn required_number(object: &json::Value, key: &str, id: &str) -> Result<f64, FixtureError> {
    object
        .get(key)
        .and_then(json::Value::as_f64)
        .ok_or_else(|| FixtureError::BadJson(format!("{id}: missing number {key}")))
}

fn number_array(object: &json::Value, key: &str, id: &str) -> Result<Vec<f64>, FixtureError> {
    let items = object
        .get(key)
        .and_then(json::Value::as_array)
        .ok_or_else(|| FixtureError::BadJson(format!("{id}: missing array {key}")))?;
    items
        .iter()
        .map(|item| {
            item.as_f64()
                .ok_or_else(|| FixtureError::BadJson(format!("{id}: non-number in {key}")))
        })
        .collect()
}

fn parse_segment(object: &json::Value, id: &str) -> Result<Segment, FixtureError> {
    Ok(Segment {
        start: required_number(object, "start", id)?,
        end: required_number(object, "end", id)?,
        voiced: object
            .get("voiced")
            .and_then(json::Value::as_bool)
            .ok_or_else(|| FixtureError::BadJson(format!("{id}: missing bool voiced")))?,
    })
}

fn parse_attempt(object: &json::Value) -> Result<FixtureAttempt, FixtureError> {
    let id = required_string(object, "id", "attempt")?;
    let skill = required_string(object, "skill", &id)?;
    let target = required_string(object, "target", &id)?;
    let expected_name = required_string(object, "expected", &id)?;
    let expected = parse_code(&id, &expected_name)?;
    let observed = number_array(object, "observed", &id)?;
    let energy = number_array(object, "energy", &id)?;
    let segments: Vec<Segment> = object
        .get("segments")
        .and_then(json::Value::as_array)
        .ok_or_else(|| FixtureError::BadJson(format!("{id}: missing array segments")))?
        .iter()
        .map(|segment| parse_segment(segment, &id))
        .collect::<Result<_, _>>()?;
    if segments.is_empty() {
        return Err(FixtureError::NoSegments(id));
    }
    if observed.len() != segments.len() * 2 {
        return Err(FixtureError::BadCurve(id));
    }
    Ok(FixtureAttempt {
        id,
        skill,
        target,
        expected,
        observed,
        segments,
        energy,
    })
}

impl FixtureSession {
    /// Parse a fixture session.
    ///
    /// # Errors
    ///
    /// Returns [`FixtureError`] for malformed JSON, a missing field, a
    /// bad curve length, an unknown diagnosis code or a duplicate id.
    pub fn parse(text: &str) -> Result<Self, FixtureError> {
        let document = json::parse(text).map_err(FixtureError::BadJson)?;
        let id = required_string(&document, "id", "session")?;
        let content_version = required_string(&document, "content_version", &id)?;
        let attempts: Vec<FixtureAttempt> = document
            .get("attempts")
            .and_then(json::Value::as_array)
            .ok_or_else(|| FixtureError::BadJson(format!("{id}: missing array attempts")))?
            .iter()
            .map(parse_attempt)
            .collect::<Result<_, _>>()?;
        let mut seen = Vec::new();
        for attempt in &attempts {
            if seen.contains(&attempt.id) {
                return Err(FixtureError::DuplicateId(attempt.id.clone()));
            }
            seen.push(attempt.id.clone());
        }
        Ok(Self {
            id,
            content_version,
            attempts,
        })
    }

    /// Total duration in seconds.
    #[must_use]
    pub fn duration(&self) -> f64 {
        self.attempts
            .iter()
            .flat_map(|attempt| attempt.segments.iter())
            .map(|segment| segment.end.max(segment.start))
            .fold(0.0, f64::max)
    }
}
