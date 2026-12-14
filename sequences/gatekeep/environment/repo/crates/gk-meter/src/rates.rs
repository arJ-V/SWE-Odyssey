//! The rate card (`crates/gk-meter/rates.toml`, ADR 0012): per route tier, whether a served request
//! is usage and how many units it is. The card in the repository is compiled in; `GK_METER_RATES`
//! or `--rates <file>` reads another one (finance trying a change on a past day before it is
//! committed).
use serde::Deserialize;
use std::collections::BTreeMap;

/// The card the meter was built with.
pub const BUILT_IN: &str = include_str!("../rates.toml");

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct TierRate {
    pub billable: bool,
    pub units: u64,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RateCard {
    tiers: BTreeMap<String, TierRate>,
    /// Where the card came from (`built-in` or a path), for the report's footer.
    pub origin: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct CardFile {
    tier: BTreeMap<String, TierFile>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct TierFile {
    billable: bool,
    #[serde(default)]
    units: Option<u64>,
}

/// What a tier is, according to the card.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Rated {
    Billed(u64),
    NotBilled,
    Unrated,
}

impl RateCard {
    pub fn parse(text: &str, origin: &str) -> Result<RateCard, String> {
        let file: CardFile = toml::from_str(text).map_err(|e| format!("{}: {}", origin, e))?;
        if file.tier.is_empty() {
            return Err(format!("{}: no [tier.*] entry", origin));
        }
        let mut tiers = BTreeMap::new();
        for (name, t) in file.tier {
            if name.is_empty() || !name.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_' || c == '-') {
                return Err(format!("{}: tier {:?} is not a tier name", origin, name));
            }
            let units = match (t.billable, t.units) {
                (true, Some(0)) | (true, None) => {
                    return Err(format!("{}: tier {} is billable and needs units of at least 1", origin, name));
                }
                (true, Some(n)) => n,
                (false, Some(_)) => return Err(format!("{}: tier {} is not billable; it takes no units", origin, name)),
                (false, None) => 0,
            };
            tiers.insert(name, TierRate { billable: t.billable, units });
        }
        Ok(RateCard { tiers, origin: origin.to_string() })
    }

    pub fn built_in() -> RateCard {
        // The built-in card is checked by a unit test; a card that does not parse never ships.
        RateCard::parse(BUILT_IN, "built-in").unwrap_or_else(|e| panic!("the built-in rate card: {}", e))
    }

    /// `--rates`, then `GK_METER_RATES`, then the built-in card.
    pub fn load(path: Option<&str>) -> Result<RateCard, String> {
        let path = path.map(str::to_string).or_else(|| std::env::var("GK_METER_RATES").ok().filter(|p| !p.is_empty()));
        match path {
            Some(p) => {
                let text = std::fs::read_to_string(&p).map_err(|e| format!("{}: {}", p, e))?;
                RateCard::parse(&text, &p)
            }
            None => Ok(RateCard::built_in()),
        }
    }

    pub fn rate(&self, tier: &str) -> Rated {
        match self.tiers.get(tier) {
            Some(TierRate { billable: true, units }) => Rated::Billed(*units),
            Some(_) => Rated::NotBilled,
            None => Rated::Unrated,
        }
    }

    pub fn tiers(&self) -> impl Iterator<Item = (&str, &TierRate)> {
        self.tiers.iter().map(|(k, v)| (k.as_str(), v))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_built_in_card_names_every_tier_of_the_routes_file() {
        let card = RateCard::built_in();
        for tier in ["standard", "bulk", "legacy", "admin", "public"] {
            assert_ne!(card.rate(tier), Rated::Unrated, "{} is not on the card", tier);
        }
        assert_eq!(card.rate("standard"), Rated::Billed(1));
        assert_eq!(card.rate("bulk"), Rated::Billed(25));
        assert_eq!(card.rate("public"), Rated::NotBilled);
        assert_eq!(card.rate("admin"), Rated::NotBilled);
    }

    #[test]
    fn a_tier_the_card_does_not_name_is_unrated() {
        assert_eq!(RateCard::built_in().rate("partner"), Rated::Unrated);
        assert_eq!(RateCard::built_in().rate(""), Rated::Unrated);
    }

    #[test]
    fn billable_tiers_need_units_and_others_take_none() {
        assert!(RateCard::parse("[tier.standard]\nbillable = true\n", "t").unwrap_err().contains("units of at least 1"));
        assert!(RateCard::parse("[tier.standard]\nbillable = true\nunits = 0\n", "t").is_err());
        assert!(RateCard::parse("[tier.public]\nbillable = false\nunits = 2\n", "t").unwrap_err().contains("takes no units"));
        assert!(RateCard::parse("[tier.Standard]\nbillable = false\n", "t").unwrap_err().contains("not a tier name"));
        assert!(RateCard::parse("", "t").is_err());
        assert!(RateCard::parse("[tier.x]\nbillable = false\nprice = 3\n", "t").is_err());
    }
}
