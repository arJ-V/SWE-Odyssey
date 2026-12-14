// Shared configuration for every module. Versions live in gradle/libs.versions.toml; every
// configuration is locked (gradle.lockfile per module) and verified (gradle/verification-metadata.xml).
plugins {
    alias(libs.plugins.kotlin.jvm) apply false
    alias(libs.plugins.kotlin.serialization) apply false
}

subprojects {
    apply(plugin = "org.jetbrains.kotlin.jvm")
    group = "com.fernbrook.cdc"
    version = "3.14.0"

    dependencyLocking {
        lockAllConfigurations()
        lockMode.set(LockMode.STRICT)
    }

    extensions.configure<org.jetbrains.kotlin.gradle.dsl.KotlinJvmProjectExtension> {
        jvmToolchain(21)
        compilerOptions {
            allWarningsAsErrors.set(false)
            freeCompilerArgs.add("-Xjsr305=strict")
        }
    }

    tasks.withType<Test>().configureEach {
        useJUnitPlatform()
        maxHeapSize = "512m"
        // Integration tests use scratch databases in the dev cluster (testkit); they skip
        // themselves when PGHOST is not set.
        environment("CDC_TEST", "1")
        testLogging { events("failed"); exceptionFormat = org.gradle.api.tasks.testing.logging.TestExceptionFormat.SHORT }
    }
}
