plugins {
    id("org.jetbrains.kotlin.jvm")
    application
}

application {
    applicationName = "cdcctl"
    mainClass.set("com.fernbrook.cdc.cli.MainKt")
    applicationDefaultJvmArgs = listOf("-Xmx256m", "-XX:+UseSerialGC", "-XX:TieredStopAtLevel=1")
}

dependencies {
    for (m in listOf("core", "policy", "source", "warehouse", "apply", "bootstrap", "parity", "dump",
                     "marts", "exports", "dq", "observe", "app")) {
        implementation(project(":$m"))
    }
    implementation(libs.clikt)
    implementation(libs.slf4j.api)
    runtimeOnly(libs.logback)
    testImplementation(project(":testkit"))
    testImplementation(platform(libs.junit.bom))
    testImplementation("org.junit.jupiter:junit-jupiter")
    testImplementation(libs.kotest.assertions)
    testRuntimeOnly("org.junit.platform:junit-platform-launcher")
}
