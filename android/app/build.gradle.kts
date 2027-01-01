import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// L'adresse du PC et la clé de signature restent hors du dépôt (`android/local.properties`).
val local = Properties().apply {
    rootProject.file("local.properties").takeIf { it.exists() }?.inputStream()?.use { load(it) }
}

android {
    namespace = "os.hermes.jarvis"
    compileSdk = 35
    defaultConfig {
        applicationId = "os.hermes.jarvis"
        minSdk = 29
        targetSdk = 35
        versionCode = 10
        versionName = "1.9"
        buildConfigField("String", "ADRESSE_PC", "\"${if (hasProperty("neutre")) "" else local.getProperty("hermes.adresse", "")}\"")
        // Un faux Tailscale, pour les essais seulement (variante `debug`).
        buildConfigField("String", "CONTROLE", "\"\"")
        buildConfigField("long", "VEILLE_LIEN_MS", "600_000L")
        ndk { abiFilters += (findProperty("abi") as String? ?: "arm64-v8a") }
    }
    buildFeatures { buildConfig = true }
    signingConfigs {
        create("hermes") {
            storeFile = local.getProperty("hermes.cle")?.let { file(it) }
            storePassword = local.getProperty("hermes.cle.mdp")
            keyAlias = "hermes"
            keyPassword = local.getProperty("hermes.cle.mdp")
        }
    }
    buildTypes {
        debug {
            buildConfigField("String", "CONTROLE", "\"${findProperty("controle") ?: ""}\"")
            (findProperty("adresse") as String?)?.let { buildConfigField("String", "ADRESSE_PC", "\"$it\"") }
            (findProperty("veille") as String?)?.let { buildConfigField("long", "VEILLE_LIEN_MS", "${it}L") }
            (findProperty("numero") as String?)?.let { defaultConfig.versionCode = it.toInt() }
        }
        release {
            signingConfig = signingConfigs.getByName("hermes")
            isMinifyEnabled = false
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    packaging { resources.excludes += setOf("**/*.dylib", "**/*.dll", "linux-*/**", "darwin-*/**", "win32-*/**", "META-INF/AL2.0", "META-INF/LGPL2.1") }
    androidResources { noCompress += "onnx" }
}

dependencies {
    implementation(files("libs/sherpa-onnx.aar"))
    implementation(files("libs/lien.aar"))
    implementation("androidx.webkit:webkit:1.12.1")
    // La liaison sans compte (Apache-2.0/MIT), et le lecteur de QR (Apache-2.0).
    implementation("computer.iroh:iroh-android:2.0.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
    implementation("com.journeyapps:zxing-android-embedded:4.3.0")
}
