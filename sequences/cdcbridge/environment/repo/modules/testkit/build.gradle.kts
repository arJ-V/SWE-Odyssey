plugins {
    id("org.jetbrains.kotlin.jvm")
}

dependencies {
    implementation(project(":core"))
    implementation(project(":policy"))
    implementation(project(":source"))
    implementation(project(":warehouse"))
    implementation(libs.slf4j.api)
    implementation(platform(libs.junit.bom))
    implementation("org.junit.jupiter:junit-jupiter-api")
}
