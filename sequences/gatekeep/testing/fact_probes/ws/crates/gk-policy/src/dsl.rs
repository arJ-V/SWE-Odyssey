use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum Effect {
    Allow,
    Deny,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct Rule {
    pub id: String,
    pub effect: Effect,
    #[serde(default)]
    pub principals: Vec<String>,
    #[serde(default)]
    pub scopes: Vec<String>,
    #[serde(default)]
    pub tenants: Vec<String>,
    #[serde(default)]
    pub actions: Vec<String>,
    #[serde(default)]
    pub resources: Vec<String>,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct Bundle {
    pub layer: String,
    pub name: String,
    pub version: i32,
    #[serde(default)]
    pub supersedes: Option<i32>,
    #[serde(default)]
    pub retires: Vec<String>,
    #[serde(default)]
    pub rule: Vec<Rule>,
}

pub fn parse(source: &str) -> Result<Bundle, String> {
    toml::from_str(source).map_err(|e| e.to_string())
}
