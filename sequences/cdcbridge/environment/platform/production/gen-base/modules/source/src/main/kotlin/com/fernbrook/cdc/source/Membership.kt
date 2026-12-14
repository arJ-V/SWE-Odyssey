package com.fernbrook.cdc.source

import com.fernbrook.cdc.policy.Policy

/**
 * A tables.yaml entry as the source side sees it: the warehouse table, the source relation it is
 * fed from, and its merge key. Kept apart from [Policy] so that reports can be built from any
 * policy file (a rehearsal's, a test's) and tested without one.
 */
data class PolicyTableRef(val table: String, val source: String, val key: List<String>) {
    companion object {
        fun of(policy: Policy): List<PolicyTableRef> =
            policy.tables.values.map { PolicyTableRef(it.name, it.source, it.key) }.sortedBy { it.table }
    }
}

/**
 * How a policy table's source relation stands in the bridge's publication.
 *
 * - [PUBLISHED]: the relation is in the publication; its changes arrive under its own name.
 * - [AS_PARTITIONS]: a partitioned table whose leaf partitions are published, without
 *   `publish_via_partition_root`: changes arrive under the leaves' names, which no entry names.
 * - [NOT_PUBLISHED]: no change of the relation reaches the bridge.
 * - [MISSING]: the source has no such relation.
 */
enum class MembershipState(val label: String) {
    PUBLISHED("published"),
    AS_PARTITIONS("as partitions"),
    NOT_PUBLISHED("not published"),
    MISSING("no such relation"),
}

data class MembershipRow(
    val ref: PolicyTableRef,
    val state: MembershipState,
    /** Leaf partitions published, for [MembershipState.AS_PARTITIONS]; empty otherwise. */
    val leavesPublished: Int = 0,
    val leavesTotal: Int = 0,
    /** The member's column list, when it was added with one (Postgres 15+). */
    val columnList: List<String>? = null,
    val rowFilter: String? = null,
)

/**
 * tables.yaml against the bridge's publication: which entries' relations the publication carries,
 * and which published tables no entry names (the bridge skips their changes and `cdcctl status`
 * lists them as skipped relations). It compares names only; what a table needs before it is
 * published is [RelationIdentity]'s business.
 */
data class MembershipReport(
    val publication: String,
    val detail: PublicationDetail?,
    val rows: List<MembershipRow>,
    /** Published tables (partition roots for leaves) that no tables.yaml entry names. */
    val unclaimed: List<String>,
) {
    val exists: Boolean get() = detail != null

    fun row(table: String): MembershipRow? = rows.firstOrNull { it.ref.table == table }

    fun inState(state: MembershipState): List<MembershipRow> = rows.filter { it.state == state }

    companion object {
        /**
         * [identities] gives, for each policy source, what the source has under that name (null:
         * nothing); a partitioned table's leaves come from it.
         */
        fun build(
            publication: String,
            detail: PublicationDetail?,
            refs: List<PolicyTableRef>,
            identities: Map<String, RelationIdentity?>,
        ): MembershipReport {
            if (detail == null) {
                val rows = refs.map { ref ->
                    MembershipRow(ref, if (identities[ref.source] == null) MembershipState.MISSING else MembershipState.NOT_PUBLISHED)
                }
                return MembershipReport(publication, null, rows, emptyList())
            }
            val effective = detail.effective.toSet()
            val rows = refs.map { ref ->
                val identity = identities[ref.source]
                val member = detail.member(ref.source)
                when {
                    identity == null -> MembershipRow(ref, MembershipState.MISSING)
                    ref.source in effective -> MembershipRow(ref, MembershipState.PUBLISHED, columnList = member?.columns, rowFilter = member?.rowFilter)
                    identity.partitioned -> {
                        val leaves = identity.leaves.map { it.relation }
                        val published = leaves.count { it in effective }
                        if (published > 0) MembershipRow(ref, MembershipState.AS_PARTITIONS, published, leaves.size)
                        else MembershipRow(ref, MembershipState.NOT_PUBLISHED, 0, leaves.size)
                    }
                    else -> MembershipRow(ref, MembershipState.NOT_PUBLISHED)
                }
            }
            val claimed = refs.map { it.source }.toSet()
            val unclaimed = detail.effective.map { detail.rootOf(it) }.filter { it !in claimed }.distinct().sorted()
            return MembershipReport(publication, detail, rows, unclaimed)
        }
    }
}
