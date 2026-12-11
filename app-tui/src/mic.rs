//! Microphone access through cpal (T25c prep).
//!
//! The real recorder opens the default input device, captures mono PCM
//! at the device's rate, converts to `f32` and stops after `max_seconds`.
//! Tests never touch this module; they use a scripted recorder.
//!
//! Recording stays on the device: nothing is written to disk, nothing is
//! uploaded (HC-7). The buffer lives in memory and is dropped with the
//! session.

use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use cpal::{SampleFormat, StreamConfig};

use crate::session::{Recorder, RecorderError, Recording};

/// A recorder backed by the default input device.
pub struct Microphone {
    /// Maximum seconds per take.
    pub max_seconds: f64,
}

impl Microphone {
    /// Create a recorder with the default take length.
    #[must_use]
    pub fn new() -> Self {
        Self { max_seconds: 4.0 }
    }
}

impl Default for Microphone {
    fn default() -> Self {
        Self::new()
    }
}

fn to_mono(samples: &[f32], channels: usize) -> Vec<f32> {
    if channels <= 1 {
        return samples.to_vec();
    }
    samples
        .chunks(channels)
        .map(|frame| frame.iter().sum::<f32>() / channels as f32)
        .collect()
}

type Sink = std::sync::Arc<std::sync::Mutex<Vec<f32>>>;
type ErrorSink = std::sync::Arc<std::sync::Mutex<Option<String>>>;
type StopFlag = std::sync::Arc<std::sync::atomic::AtomicBool>;

fn open_stream_f32(
    device: &cpal::Device,
    config: StreamConfig,
    buffer: &Sink,
    stop_flag: &StopFlag,
    error_sink: &ErrorSink,
    channels: usize,
    limit: usize,
) -> Result<cpal::Stream, RecorderError> {
    let data = std::sync::Arc::clone(buffer);
    let stop = std::sync::Arc::clone(stop_flag);
    let on_error = std::sync::Arc::clone(error_sink);
    device
        .build_input_stream::<f32, _, _>(
            config,
            move |samples: &[f32], _| {
                if stop.load(std::sync::atomic::Ordering::Relaxed) {
                    return;
                }
                let mono = to_mono(samples, channels);
                let mut guard = data.lock().expect("audio buffer lock");
                guard.extend_from_slice(&mono);
                if guard.len() >= limit {
                    stop.store(true, std::sync::atomic::Ordering::Relaxed);
                }
            },
            move |error| {
                *on_error.lock().expect("error lock") = Some(error.to_string());
            },
            None,
        )
        .map_err(|error| RecorderError {
            reason: format!("无法打开录音流：{error}"),
        })
}

fn open_stream_i16(
    device: &cpal::Device,
    config: StreamConfig,
    buffer: &Sink,
    stop_flag: &StopFlag,
    error_sink: &ErrorSink,
    channels: usize,
    limit: usize,
) -> Result<cpal::Stream, RecorderError> {
    let data = std::sync::Arc::clone(buffer);
    let stop = std::sync::Arc::clone(stop_flag);
    let on_error = std::sync::Arc::clone(error_sink);
    device
        .build_input_stream::<i16, _, _>(
            config,
            move |samples: &[i16], _| {
                if stop.load(std::sync::atomic::Ordering::Relaxed) {
                    return;
                }
                let floats: Vec<f32> = samples
                    .iter()
                    .map(|sample| f32::from(*sample) / 32_768.0)
                    .collect();
                let mono = to_mono(&floats, channels);
                let mut guard = data.lock().expect("audio buffer lock");
                guard.extend_from_slice(&mono);
                if guard.len() >= limit {
                    stop.store(true, std::sync::atomic::Ordering::Relaxed);
                }
            },
            move |error| {
                *on_error.lock().expect("error lock") = Some(error.to_string());
            },
            None,
        )
        .map_err(|error| RecorderError {
            reason: format!("无法打开录音流：{error}"),
        })
}

fn capture(max_seconds: f64) -> Result<Recording, RecorderError> {
    let host = cpal::default_host();
    let device = host.default_input_device().ok_or_else(|| RecorderError {
        reason: "没有可用的麦克风".to_owned(),
    })?;
    let supported = device
        .default_input_config()
        .map_err(|error| RecorderError {
            reason: format!("麦克风配置不可用：{error}"),
        })?;
    let sample_rate = supported.sample_rate();
    let channels = usize::from(supported.channels());
    let config: StreamConfig = supported.config();
    let sample_format = supported.sample_format();
    let limit = (max_seconds * f64::from(sample_rate)) as usize;
    let buffer: std::sync::Arc<std::sync::Mutex<Vec<f32>>> =
        std::sync::Arc::new(std::sync::Mutex::new(Vec::with_capacity(limit)));
    let stop = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
    let stop_flag = std::sync::Arc::clone(&stop);
    let error_flag = std::sync::Arc::new(std::sync::Mutex::new(None::<String>));
    let error_sink = std::sync::Arc::clone(&error_flag);
    let stream = match sample_format {
        SampleFormat::F32 => open_stream_f32(
            &device,
            config,
            &buffer,
            &stop_flag,
            &error_sink,
            channels,
            limit,
        )?,
        SampleFormat::I16 => open_stream_i16(
            &device,
            config,
            &buffer,
            &stop_flag,
            &error_sink,
            channels,
            limit,
        )?,
        other => {
            return Err(RecorderError {
                reason: format!("不支持的采样格式：{other:?}"),
            });
        }
    };
    stream.play().map_err(|error| RecorderError {
        reason: format!("无法开始录音：{error}"),
    })?;
    let deadline =
        std::time::Instant::now() + std::time::Duration::from_secs_f64(max_seconds + 1.0);
    loop {
        if stop.load(std::sync::atomic::Ordering::Relaxed) || std::time::Instant::now() >= deadline
        {
            break;
        }
        std::thread::sleep(std::time::Duration::from_millis(10));
    }
    drop(stream);
    if let Some(reason) = error_flag.lock().expect("error lock").take() {
        return Err(RecorderError {
            reason: format!("录音出错：{reason}"),
        });
    }
    let samples = buffer.lock().expect("audio buffer lock").clone();
    if samples.is_empty() {
        return Err(RecorderError {
            reason: "没有录到声音".to_owned(),
        });
    }
    Ok(Recording {
        samples,
        sample_rate,
    })
}

impl Recorder for Microphone {
    fn record(&mut self, max_seconds: f64) -> Result<Recording, RecorderError> {
        capture(max_seconds.min(self.max_seconds))
    }
}
