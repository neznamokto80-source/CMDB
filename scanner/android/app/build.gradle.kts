import java.util.Properties

plugins {
    id("com.android.application")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

// Release signing key: set CMDB_KEY_PROPERTIES to the key.properties file path.
// There is no default path. Release build fails without a key (no debug-key fallback).
val keyPropertiesPath = System.getenv("CMDB_KEY_PROPERTIES")
val keyPropertiesFile = if (keyPropertiesPath != null && keyPropertiesPath.isNotBlank()) file(keyPropertiesPath) else null
val hasReleaseKey = keyPropertiesFile != null && keyPropertiesFile.exists()
val releaseBuildRequested = gradle.startParameter.taskNames.any {
    it.contains("release", ignoreCase = true)
}
if (releaseBuildRequested && !hasReleaseKey) {
    throw GradleException(
        "Release signing key is missing. Set environment variable CMDB_KEY_PROPERTIES " +
            "to the path of key.properties (storeFile, storePassword, keyAlias, keyPassword). " +
            "Current value: ${keyPropertiesPath ?: "<not set>"}"
    )
}
val keyProperties = Properties()
if (hasReleaseKey) {
    keyPropertiesFile!!.inputStream().use { keyProperties.load(it) }
}

android {
    namespace = "com.cmdb.cmdb_scanner"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        applicationId = "com.cmdb.cmdb_scanner"
        minSdk = 26
        targetSdk = flutter.targetSdkVersion
        versionCode = flutter.versionCode
        versionName = flutter.versionName
    }

    signingConfigs {
        create("release") {
            if (hasReleaseKey) {
                keyAlias = keyProperties["keyAlias"] as String
                keyPassword = keyProperties["keyPassword"] as String
                storeFile = file(keyProperties["storeFile"] as String)
                storePassword = keyProperties["storePassword"] as String
            }
        }
    }

    buildTypes {
        release {
            signingConfig = if (hasReleaseKey) {
                signingConfigs.getByName("release")
            } else {
                null
            }
            isMinifyEnabled = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

flutter {
    source = "../.."
}
