# Keep kotlinx.serialization serializers
-keepattributes *Annotation*, InnerClasses
-dontnote kotlinx.serialization.SerializationKt
-keep,includedescriptorclasses class dev.watchairecorder.wear.protocol.**$$serializer { *; }
-keepclassmembers class dev.watchairecorder.wear.protocol.** {
    *** Companion;
}
