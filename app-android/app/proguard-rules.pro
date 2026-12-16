# Keep the JNA bridge and generated UniFFI surface: both are reached by
# reflection/native naming from the Rust cdylib.
-keep class com.sun.jna.** { *; }
-keep class * implements com.sun.jna.** { *; }
-keep class uniffi.** { *; }
-keepattributes *Annotation*
-dontwarn java.awt.**
