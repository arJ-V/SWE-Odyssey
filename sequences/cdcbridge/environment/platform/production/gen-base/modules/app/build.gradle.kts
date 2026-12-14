plugins {
    id("org.jetbrains.kotlin.jvm")
}

dependencies {
    implementation(project(":core"))
    implementation(project(":policy"))
    implementation(project(":source"))
    implementation(project(":warehouse"))
    implementation(project(":apply"))
    implementation(project(":observe"))
    implementation(libs.slf4j.api)
    runtimeOnly(libs.logback)
    testImplementation(project(":testkit"))
    testImplementation(platform(libs.junit.bom))
    testImplementation("org.junit.jupiter:junit-jupiter")
    testImplementation(libs.kotest.assertions)
    testRuntimeOnly("org.junit.platform:junit-platform-launcher")
}
