# Keep kotlinx.serialization serializers & @Serializable DTOs
-keepattributes *Annotation*, InnerClasses, Signature, EnclosingMethod
-dontnote kotlinx.serialization.SerializationKt
-keep,includedescriptorclasses class dev.watchairecorder.wear.protocol.**$$serializer { *; }
-keepclassmembers class dev.watchairecorder.wear.protocol.** {
    *** Companion;
}
-keep @kotlinx.serialization.Serializable class * { *; }
-keepclassmembers class * {
    @kotlinx.serialization.SerialName <fields>;
}

# Keep Wear services, activities, application, and WorkManager worker
-keep class dev.watchairecorder.wear.WatchApp { *; }
-keep class dev.watchairecorder.wear.MainActivity { *; }
-keep class dev.watchairecorder.wear.SettingsActivity { *; }
-keep class dev.watchairecorder.wear.service.WatchRecorderService { *; }
-keep class dev.watchairecorder.wear.datalayer.WearAckListenerService { *; }
-keep class dev.watchairecorder.wear.sync.PendingUploadWorker {
    public <init>(android.content.Context, androidx.work.WorkerParameters);
}
