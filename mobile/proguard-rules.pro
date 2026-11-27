# Keep kotlinx.serialization serializers & @Serializable DTOs
-keepattributes *Annotation*, InnerClasses, Signature
-dontnote kotlinx.serialization.SerializationKt
-keep,includedescriptorclasses class dev.watchairecorder.mobile.network.** { *; }
-keep,includedescriptorclasses class dev.watchairecorder.mobile.wear.** { *; }
-keepclassmembers class kotlinx.serialization.json.** {
    *** Companion;
}
-keepclasseswithmembers class * {
    kotlinx.serialization.KSerializer serializer(...);
}
-if @kotlinx.serialization.Serializable class **
-keepclassmembers class <1> {
    static <1>$Companion Companion;
}
-if @kotlinx.serialization.Serializable class **
-keepclassmembers class <1>$$serializer {
    *;
}

# Room Database, Entities & DAOs
-keep class * extends androidx.room.RoomDatabase
-keep @androidx.room.Entity class * { *; }
-keep @androidx.room.Dao class * { *; }
-keep class dev.watchairecorder.mobile.data.local.** { *; }

# Android Components & WorkManager Worker
-keep class dev.watchairecorder.mobile.WatchAiApp
-keep class dev.watchairecorder.mobile.workers.UploadWorker { *; }
-keep class dev.watchairecorder.mobile.wear.WearDataListenerService { *; }
-keep class dev.watchairecorder.mobile.recording.PhoneRecorderService { *; }
-keep class dev.watchairecorder.mobile.recording.MicTriggerActivity { *; }
-keep class dev.watchairecorder.mobile.ui.MainActivity { *; }

# OkHttp & Okio
-keep class okhttp3.** { *; }
-keep interface okhttp3.** { *; }
-dontwarn okhttp3.**
-dontwarn okio.**
-dontwarn javax.annotation.**
-dontwarn org.conscrypt.**
-dontwarn org.bouncycastle.**
-dontwarn org.openjsse.**
