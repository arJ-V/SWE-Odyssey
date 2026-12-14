//! Children and their chains, as the credential inventory shows them.
//!
//! The child endpoint (`POST /v1/tokens/child`, ADR 0002 "Children") records every child it mints
//! in `gk.token_children` with the token it was minted from (`parent_jti`). The parent may itself be
//! a child, so the rows form trees whose roots are issued root tokens (`gk.tokens`). A child's
//! *chain* is the path from its root token down to it: `[root, child, grandchild, ...]`.
//!
//! The inventory groups children under their root and shows, for each, its chain and its state.
//! A child's own `revoked` is what the gateway checks for it; whether an ancestor is revoked or
//! expired is shown beside it (`ancestor_revoked`, `ancestor_expired`) so that an operator who
//! revokes a root can see which children were minted from it and revoke those too.
//!
//! Rows whose parent is neither a root token nor another child of the same tenant are *orphans*
//! (the parent row was removed, or it belongs to another tenant); they are listed apart, never
//! dropped.
use crate::model::{ChildRow, TokenRow};
use serde::Serialize;
use std::collections::{BTreeMap, BTreeSet};

/// The longest chain the console follows; deeper rows are reported as cycles or orphans.
pub const MAX_DEPTH: usize = 32;

#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct ChildEntry {
    #[serde(flatten)]
    pub child: ChildRow,
    /// Token ids from the root token to this child, both included.
    pub chain: Vec<String>,
    /// 1 for a child of a root token, 2 for a grandchild, ...
    pub depth: usize,
    pub expired: bool,
    /// Some ancestor in the chain (root included) is revoked.
    pub ancestor_revoked: bool,
    /// Some ancestor in the chain (root included) has expired.
    pub ancestor_expired: bool,
}

impl ChildEntry {
    /// The child itself can be presented: neither revoked nor expired.
    pub fn live(&self) -> bool {
        !self.child.revoked && !self.expired
    }
}

#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct RootEntry {
    #[serde(flatten)]
    pub token: TokenRow,
    pub expired: bool,
    /// Every child minted from this root, at any depth, in chain order (a parent before its
    /// children, siblings by jti).
    pub children: Vec<ChildEntry>,
}

#[derive(Debug, Clone, Serialize, PartialEq, Eq, Default)]
pub struct Forest {
    pub roots: Vec<RootEntry>,
    /// Children whose chain does not reach a root token of the tenant.
    pub orphans: Vec<ChildEntry>,
}

impl Forest {
    pub fn child_count(&self) -> usize {
        self.roots.iter().map(|r| r.children.len()).sum::<usize>() + self.orphans.len()
    }

    /// The entry of the child `jti`, wherever it is.
    pub fn child(&self, jti: &str) -> Option<&ChildEntry> {
        self.roots.iter().flat_map(|r| r.children.iter()).chain(self.orphans.iter()).find(|c| c.child.jti == jti)
    }
}

/// Build the forest of one tenant's root tokens and children, at business time `now`.
pub fn build(roots: Vec<TokenRow>, children: Vec<ChildRow>, now: i64) -> Forest {
    let root_ids: BTreeMap<String, (bool, bool)> = roots.iter().map(|r| (r.jti.clone(), (r.revoked, r.exp <= now))).collect();
    let by_jti: BTreeMap<String, ChildRow> = children.iter().map(|c| (c.jti.clone(), c.clone())).collect();
    let mut kids: BTreeMap<String, Vec<String>> = BTreeMap::new();
    for c in &children {
        kids.entry(c.parent_jti.clone()).or_default().push(c.jti.clone());
    }
    for list in kids.values_mut() {
        list.sort();
    }

    let mut placed: BTreeSet<String> = BTreeSet::new();
    let mut out = Forest::default();
    for root in roots {
        let mut entries = Vec::new();
        let (r_revoked, r_expired) = (root.revoked, root.exp <= now);
        // Depth-first from the root: a parent before its children.
        let mut stack: Vec<(String, Vec<String>, bool, bool)> = Vec::new();
        for k in kids.get(&root.jti).into_iter().flatten().rev() {
            stack.push((k.clone(), vec![root.jti.clone()], r_revoked, r_expired));
        }
        while let Some((jti, path, anc_revoked, anc_expired)) = stack.pop() {
            if path.len() > MAX_DEPTH || placed.contains(&jti) {
                continue;
            }
            let Some(row) = by_jti.get(&jti) else { continue };
            placed.insert(jti.clone());
            let mut chain = path.clone();
            chain.push(jti.clone());
            let expired = row.exp <= now;
            let entry = ChildEntry {
                child: row.clone(),
                depth: chain.len() - 1,
                chain: chain.clone(),
                expired,
                ancestor_revoked: anc_revoked,
                ancestor_expired: anc_expired,
            };
            for k in kids.get(&jti).into_iter().flatten().rev() {
                stack.push((k.clone(), chain.clone(), anc_revoked || row.revoked, anc_expired || expired));
            }
            entries.push(entry);
        }
        out.roots.push(RootEntry { token: root, expired: r_expired, children: entries });
    }

    // What no root reached: follow each one up as far as the rows go, for its partial chain.
    for c in &children {
        if placed.contains(&c.jti) {
            continue;
        }
        let mut chain = vec![c.jti.clone()];
        let mut at = c.parent_jti.clone();
        let mut anc_revoked = false;
        let mut anc_expired = false;
        let mut seen = BTreeSet::from([c.jti.clone()]);
        while chain.len() <= MAX_DEPTH {
            if let Some((revoked, expired)) = root_ids.get(&at) {
                anc_revoked |= *revoked;
                anc_expired |= *expired;
                chain.insert(0, at.clone());
                break;
            }
            let Some(p) = by_jti.get(&at) else {
                chain.insert(0, at.clone());
                break;
            };
            if !seen.insert(p.jti.clone()) {
                break;
            }
            anc_revoked |= p.revoked;
            anc_expired |= p.exp <= now;
            chain.insert(0, p.jti.clone());
            at = p.parent_jti.clone();
        }
        out.orphans.push(ChildEntry {
            child: c.clone(),
            depth: chain.len() - 1,
            chain,
            expired: c.exp <= now,
            ancestor_revoked: anc_revoked,
            ancestor_expired: anc_expired,
        });
    }
    out.orphans.sort_by(|a, b| a.child.jti.cmp(&b.child.jti));
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    const NOW: i64 = 1_000_000;

    fn root(jti: &str, revoked: bool, exp: i64) -> TokenRow {
        TokenRow { jti: jti.into(), tenant: "t-devco".into(), sub: "integration".into(), scopes: vec!["orders:read".into()], issued_at: 0, exp, revoked }
    }

    fn child(jti: &str, parent: &str, revoked: bool, exp: i64) -> ChildRow {
        ChildRow {
            jti: jti.into(),
            parent_jti: parent.into(),
            tenant: "t-devco".into(),
            scopes: vec!["orders:read".into()],
            path_prefix: None,
            label: Some(format!("label-{}", jti)),
            exp,
            revoked,
        }
    }

    #[test]
    fn chains_run_from_the_root() {
        let f = build(
            vec![root("r1", false, NOW + 100), root("r2", false, NOW + 100)],
            vec![child("c1", "r1", false, NOW + 50), child("c2", "c1", false, NOW + 50), child("c3", "r1", false, NOW + 50)],
            NOW,
        );
        assert_eq!(f.child_count(), 3);
        let r1 = &f.roots[0];
        let order: Vec<&str> = r1.children.iter().map(|c| c.child.jti.as_str()).collect();
        assert_eq!(order, vec!["c1", "c2", "c3"], "a parent before its children, siblings by jti");
        assert_eq!(f.child("c2").unwrap().chain, vec!["r1", "c1", "c2"]);
        assert_eq!(f.child("c2").unwrap().depth, 2);
        assert!(f.roots[1].children.is_empty());
        assert!(f.orphans.is_empty());
    }

    #[test]
    fn ancestors_states_reach_descendants() {
        let f = build(
            vec![root("r1", true, NOW + 100)],
            vec![child("c1", "r1", false, NOW - 1), child("c2", "c1", false, NOW + 50)],
            NOW,
        );
        let c1 = f.child("c1").unwrap();
        assert!(c1.ancestor_revoked && c1.expired && !c1.live());
        let c2 = f.child("c2").unwrap();
        assert!(c2.ancestor_revoked);
        assert!(c2.ancestor_expired, "c1 expired, and c1 is c2's ancestor");
        assert!(c2.live(), "c2's own state: neither revoked nor expired");
    }

    #[test]
    fn revoked_children_are_shown_not_dropped() {
        let f = build(vec![root("r1", false, NOW + 100)], vec![child("c1", "r1", true, NOW + 50)], NOW);
        let c1 = f.child("c1").unwrap();
        assert!(c1.child.revoked);
        assert!(!c1.live());
        assert!(!c1.ancestor_revoked);
    }

    #[test]
    fn orphans_keep_their_partial_chain() {
        let f = build(
            vec![root("r1", false, NOW + 100)],
            vec![child("c9", "gone", false, NOW + 50), child("c10", "c9", true, NOW + 50)],
            NOW,
        );
        assert!(f.roots[0].children.is_empty());
        assert_eq!(f.orphans.len(), 2);
        assert_eq!(f.child("c10").unwrap().chain, vec!["gone", "c9", "c10"]);
        assert_eq!(f.child("c9").unwrap().chain, vec!["gone", "c9"]);
    }

    #[test]
    fn cycles_end() {
        let f = build(vec![], vec![child("a", "b", false, NOW + 1), child("b", "a", false, NOW + 1)], NOW);
        assert_eq!(f.orphans.len(), 2);
        assert!(f.orphans.iter().all(|o| o.chain.len() <= 3));
    }

    #[test]
    fn serialises_flat() {
        let f = build(vec![root("r1", false, NOW + 100)], vec![child("c1", "r1", false, NOW + 50)], NOW);
        let v = serde_json::to_value(&f).unwrap();
        assert_eq!(v["roots"][0]["jti"], "r1");
        assert_eq!(v["roots"][0]["children"][0]["jti"], "c1");
        assert_eq!(v["roots"][0]["children"][0]["chain"][0], "r1");
        assert_eq!(v["roots"][0]["children"][0]["label"], "label-c1");
    }
}
