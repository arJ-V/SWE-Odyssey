// cdcbridge: one Gradle build, one subproject per module under modules/ (docs/architecture.md).
// Adding or removing a module changes the build inputs the gate pins (ADR 0013).
rootProject.name = "cdcbridge"

pluginManagement {
    repositories {
        gradlePluginPortal()
        mavenCentral()
    }
}

dependencyResolutionManagement {
    repositories {
        mavenCentral()
    }
}

val modules = listOf(
    "core", "policy", "source", "warehouse", "apply", "bootstrap", "parity", "dump",
    "marts", "exports", "dq", "observe", "app", "cli", "testkit",
)
for (m in modules) {
    include(":$m")
    project(":$m").projectDir = file("modules/$m")
}
