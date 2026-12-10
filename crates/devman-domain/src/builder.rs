//! Validated Project Builder and inventory values (Alpha 0.2).
//! These types carry no execution authority and assert no hardware compatibility.

use crate::ProjectId;
use std::{error::Error, fmt};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Field { Name, Manufacturer, Model, Capabilities, Notes }
impl Field {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Name => "name", Self::Manufacturer => "manufacturer", Self::Model => "model",
            Self::Capabilities => "capabilities", Self::Notes => "notes",
        }
    }
    /// Maximum UTF-8 length after trimming.
    pub fn max_len(self) -> usize {
        match self { Self::Name | Self::Manufacturer | Self::Model => 128, Self::Capabilities => 1024, Self::Notes => 2048 }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BuilderValidation {
    Empty(Field), TooLong(Field), ControlCharacter(Field),
    Quantity, Kind, Verification, Decision, Stage, RecordId, TemplateId,
}
impl fmt::Display for BuilderValidation {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Empty(field) => write!(f, "{} is empty after trimming", field.as_str()),
            Self::TooLong(field) => write!(f, "{} exceeds {} UTF-8 bytes", field.as_str(), field.max_len()),
            Self::ControlCharacter(field) => write!(f, "{} contains a control character", field.as_str()),
            Self::Quantity => f.write_str("quantity must be in 0..=1000000"),
            Self::Kind => f.write_str("kind must be hardware or software"),
            Self::Verification => f.write_str("verification must be unverified or verified"),
            Self::Decision => f.write_str("decision must be confirmed or incompatible"),
            Self::Stage => f.write_str("build stage must be planning, built, or sold"),
            Self::RecordId => f.write_str("record ID must be exactly 32 lowercase hex digits and not all zero"),
            Self::TemplateId => f.write_str("template ID must be 1..=64 lowercase letters, digits or hyphens"),
        }
    }
}
impl Error for BuilderValidation {}

/// Trimmed, bounded text. Only notes may contain line breaks and tabs.
pub fn bounded_text(field: Field, value: &str) -> Result<String, BuilderValidation> {
    let normalized = value.trim();
    if normalized.is_empty() && field == Field::Name { return Err(BuilderValidation::Empty(field)); }
    if normalized.len() > field.max_len() { return Err(BuilderValidation::TooLong(field)); }
    let multiline = field == Field::Notes;
    if normalized.chars().any(|c| c.is_control() && !(multiline && matches!(c, '\n' | '\t'))) {
        return Err(BuilderValidation::ControlCharacter(field));
    }
    Ok(normalized.to_owned())
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct RecordId(ProjectId);
impl RecordId {
    pub fn parse(value: &str) -> Result<Self, BuilderValidation> {
        ProjectId::parse(value).map(Self).map_err(|_| BuilderValidation::RecordId)
    }
    pub fn as_bytes(&self) -> &[u8; 16] { self.0.as_bytes() }
}
impl fmt::Display for RecordId {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result { self.0.fmt(f) }
}

pub fn template_id(value: &str) -> Result<&str, BuilderValidation> {
    let valid = (1..=64).contains(&value.len())
        && value.bytes().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'-');
    if valid { Ok(value) } else { Err(BuilderValidation::TemplateId) }
}

macro_rules! text_enum {
    ($name:ident, $error:ident, $($variant:ident => $text:literal),+) => {
        #[derive(Debug, Clone, Copy, PartialEq, Eq)]
        pub enum $name { $($variant),+ }
        impl $name {
            pub fn parse(value: &str) -> Result<Self, BuilderValidation> {
                match value { $($text => Ok(Self::$variant),)+ _ => Err(BuilderValidation::$error) }
            }
            pub fn as_str(self) -> &'static str { match self { $(Self::$variant => $text),+ } }
        }
    };
}
text_enum!(ComponentKind, Kind, Hardware => "hardware", Software => "software");
text_enum!(BuildStage, Stage, Planning => "planning", Built => "built", Sold => "sold");
// Whether the owner has checked that the inventory record describes the real item.
text_enum!(Verification, Verification, Unverified => "unverified", Verified => "verified");
// A manual, per-requirement owner decision. There is no automatic decision.
text_enum!(Decision, Decision, Confirmed => "confirmed", Incompatible => "incompatible");

/// Result of comparing one requirement with the inventory.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MatchStatus { Confirmed, Possible, Missing, Incompatible }
impl MatchStatus {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Confirmed => "confirmed", Self::Possible => "possible",
            Self::Missing => "missing", Self::Incompatible => "incompatible",
        }
    }
}

pub const MAX_QUANTITY: i64 = 1_000_000;

/// Validated inventory content. `identified == false` records an unknown or
/// unidentified component; such a component can never be confirmed compatible.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct InventoryDraft {
    pub kind: ComponentKind,
    pub name: String,
    pub manufacturer: String,
    pub model: String,
    pub quantity: u32,
    pub capabilities: String,
    pub notes: String,
    pub identified: bool,
    pub verification: Verification,
    _validated: (),
}
impl InventoryDraft {
    #[allow(clippy::too_many_arguments)]
    pub fn parse(kind: &str, name: &str, manufacturer: &str, model: &str, quantity: i64,
        capabilities: &str, notes: &str, identified: bool, verification: &str) -> Result<Self, BuilderValidation> {
        if !(0..=MAX_QUANTITY).contains(&quantity) { return Err(BuilderValidation::Quantity); }
        Ok(Self {
            kind: ComponentKind::parse(kind)?,
            name: bounded_text(Field::Name, name)?,
            manufacturer: bounded_text(Field::Manufacturer, manufacturer)?,
            model: bounded_text(Field::Model, model)?,
            quantity: quantity as u32,
            capabilities: bounded_text(Field::Capabilities, capabilities)?,
            notes: bounded_text(Field::Notes, notes)?,
            identified,
            verification: Verification::parse(verification)?,
            _validated: (),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn inventory_text_is_trimmed_and_bounded() {
        let d = InventoryDraft::parse("hardware", "  Pixel  ", " Google ", "", 2, "adb, fastboot", "line one\n\tline two", true, "verified").unwrap();
        assert_eq!((d.name.as_str(), d.manufacturer.as_str(), d.model.as_str(), d.quantity), ("Pixel", "Google", "", 2));
        assert_eq!(d.notes, "line one\n\tline two");
        let parse = |name: &str, quantity: i64, capabilities: &str, notes: &str| InventoryDraft::parse("software", name, "", "", quantity, capabilities, notes, false, "unverified");
        assert_eq!(parse(" \n", 1, "", ""), Err(BuilderValidation::Empty(Field::Name)));
        assert_eq!(parse(&"a".repeat(129), 1, "", ""), Err(BuilderValidation::TooLong(Field::Name)));
        assert_eq!(parse("a\0b", 1, "", ""), Err(BuilderValidation::ControlCharacter(Field::Name)));
        assert_eq!(parse("a", 1, "x\ny", ""), Err(BuilderValidation::ControlCharacter(Field::Capabilities)));
        assert_eq!(parse("a", 1, "", &"n".repeat(2049)), Err(BuilderValidation::TooLong(Field::Notes)));
        assert_eq!(parse("a", -1, "", ""), Err(BuilderValidation::Quantity));
        assert_eq!(parse("a", MAX_QUANTITY + 1, "", ""), Err(BuilderValidation::Quantity));
        assert!(parse("a", 0, "", "").is_ok());
    }
    #[test]
    fn enumerations_and_identifiers_reject_unknown_values() {
        assert_eq!(ComponentKind::parse("tool"), Err(BuilderValidation::Kind));
        assert_eq!(Verification::parse("Verified"), Err(BuilderValidation::Verification));
        assert_eq!(Decision::parse("possible"), Err(BuilderValidation::Decision));
        assert_eq!(Decision::parse("confirmed").unwrap().as_str(), "confirmed");
        assert_eq!(RecordId::parse(&"0".repeat(32)), Err(BuilderValidation::RecordId));
        assert_eq!(RecordId::parse("xyz"), Err(BuilderValidation::RecordId));
        assert_eq!(RecordId::parse("000102030405060708090a0b0c0d0e0f").unwrap().to_string(), "000102030405060708090a0b0c0d0e0f");
        assert!(template_id("local-ai-workstation").is_ok());
        for bad in ["", "Has Space", "UPPER", &"a".repeat(65)] { assert_eq!(template_id(bad), Err(BuilderValidation::TemplateId)); }
    }
}
