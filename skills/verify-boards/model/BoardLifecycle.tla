\* Model of the collaborative board store in src/spec_workbench/boards.py.
\* One board, two items, one link, one thread, two comments, two fields,
\* up to four sequential operations mirroring SQLite BEGIN IMMEDIATE isolation.
\* Guards mirror BoardStore.apply and its nine handlers: role enforcement,
\* retired ID reservation, live endpoints for links/threads, field-level CAS,
\* board-level CAS, thread-author resolution checks, and idempotent receipts.
---- MODULE BoardLifecycle ----
EXTENDS Naturals, Sequences, FiniteSets

Items == {"i1", "i2"}
Links == {"l1"}
Threads == {"t1"}
Comments == {"t1", "c1"}
Fields == {"title", "x"}
MaxOps == 4
OpSeq == <<"o1", "o2", "o3", "o4">>
OpIds == {"o1", "o2", "o3", "o4"}
CommentOps == {"thread_add", "thread_reply", "thread_resolve"}

Ed == [id |-> "e", role |-> "editor", verified |-> TRUE]
M1 == [id |-> "m1", role |-> "member", verified |-> TRUE]
M1Unv == [id |-> "m1", role |-> "member", verified |-> FALSE]
M2 == [id |-> "m2", role |-> "member", verified |-> TRUE]
NoActor == [id |-> "none", role |-> "none", verified |-> FALSE]
Actors == {Ed, M1, M1Unv, M2}

SameActor(a, b) == a.id = b.id /\ a.verified = b.verified
CanMutate(a, kind) == ~(a.role = "member" /\ kind \notin CommentOps)

VARIABLES
    items,         \* SUBSET Items currently live on the board
    retiredItems,  \* SUBSET Items retired by item_remove (_retired_items)
    fieldVer,      \* [Items -> [Fields -> 0..MaxOps]] per-field versions
    links,         \* [Links -> record] active links and endpoints
    retiredLinks,  \* SUBSET Links retired by link_remove or item_remove
    threads,       \* [Threads -> record] comment threads (preserved after item_remove)
    receipts,      \* [OpIds -> record] accepted operation receipts
    revision       \* 0..MaxOps monotonic board revision

vars == <<items, retiredItems, fieldVer, links, retiredLinks, threads, receipts, revision>>

Init ==
    /\ items = {}
    /\ retiredItems = {}
    /\ fieldVer = [i \in Items |-> [f \in Fields |-> 0]]
    /\ links = [l \in Links |-> [active |-> FALSE, from |-> "none", to |-> "none"]]
    /\ retiredLinks = {}
    /\ threads = [t \in Threads |->
        [active |-> FALSE, item |-> "none", author |-> NoActor, resolved |-> FALSE, comments |-> {}]]
    /\ receipts = [op \in OpIds |->
        [actor |-> NoActor, kind |-> "unused", target |-> "none",
         expected |-> 0, beforeVer |-> 0, afterVer |-> 0]]
    /\ revision = 0

Commit(op, a, kind, target, exp, bver, aver) ==
    /\ receipts' = [receipts EXCEPT ![op] =
        [actor |-> a, kind |-> kind, target |-> target,
         expected |-> exp, beforeVer |-> bver, afterVer |-> aver]]
    /\ revision' = revision + 1

\* _item_add + _reserve: editor adds fresh non-retired item, sets all field versions to revision + 1
ItemAdd ==
    /\ revision < MaxOps
    /\ LET op == OpSeq[revision + 1] IN
       \E a \in Actors, i \in Items :
           /\ CanMutate(a, "item_add")
           /\ i \notin items /\ i \notin retiredItems
           /\ items' = items \cup {i}
           /\ fieldVer' = [fieldVer EXCEPT ![i] = [f \in Fields |-> revision + 1]]
           /\ Commit(op, a, "item_add", i, 0, 0, revision + 1)
           /\ UNCHANGED <<retiredItems, links, retiredLinks, threads>>

\* _item_edit: editor patches one field iff expected equals its current field version
ItemEdit ==
    /\ revision < MaxOps
    /\ LET op == OpSeq[revision + 1] IN
       \E a \in Actors, i \in Items, f \in Fields, exp \in 0..MaxOps :
           /\ CanMutate(a, "item_edit")
           /\ i \in items
           /\ exp = fieldVer[i][f]
           /\ fieldVer' = [fieldVer EXCEPT ![i][f] = revision + 1]
           /\ Commit(op, a, "item_edit", i, exp, fieldVer[i][f], revision + 1)
           /\ UNCHANGED <<items, retiredItems, links, retiredLinks, threads>>

\* _item_remove + _board_cas: editor checks board revision, retires item and incident links, keeps threads
ItemRemove ==
    /\ revision < MaxOps
    /\ LET op == OpSeq[revision + 1] IN
       \E a \in Actors, i \in Items, exp \in 0..MaxOps :
           /\ CanMutate(a, "item_remove")
           /\ exp = revision
           /\ i \in items
           /\ LET incident == {l \in Links : links[l].active /\ (links[l].from = i \/ links[l].to = i)} IN
              /\ items' = items \ {i}
              /\ retiredItems' = retiredItems \cup {i}
              /\ links' = [l \in Links |->
                  IF l \in incident THEN [active |-> FALSE, from |-> "none", to |-> "none"] ELSE links[l]]
              /\ retiredLinks' = retiredLinks \cup incident
              /\ Commit(op, a, "item_remove", i, exp, revision, revision + 1)
              /\ UNCHANGED <<fieldVer, threads>>

\* _link_add + _reserve: editor adds fresh non-retired link whose endpoints are both live items
LinkAdd ==
    /\ revision < MaxOps
    /\ LET op == OpSeq[revision + 1] IN
       \E a \in Actors, l \in Links, src \in Items, dst \in Items :
           /\ CanMutate(a, "link_add")
           /\ ~links[l].active /\ l \notin retiredLinks
           /\ src \in items /\ dst \in items
           /\ links' = [links EXCEPT ![l] = [active |-> TRUE, from |-> src, to |-> dst]]
           /\ Commit(op, a, "link_add", l, 0, 0, revision + 1)
           /\ UNCHANGED <<items, retiredItems, fieldVer, retiredLinks, threads>>

\* _link_remove: editor removes an active link and retires its id
LinkRemove ==
    /\ revision < MaxOps
    /\ LET op == OpSeq[revision + 1] IN
       \E a \in Actors, l \in Links :
           /\ CanMutate(a, "link_remove")
           /\ links[l].active
           /\ links' = [links EXCEPT ![l] = [active |-> FALSE, from |-> "none", to |-> "none"]]
           /\ retiredLinks' = retiredLinks \cup {l}
           /\ Commit(op, a, "link_remove", l, 0, 0, revision + 1)
           /\ UNCHANGED <<items, retiredItems, fieldVer, threads>>

\* _thread_add + _reserve: any board actor opens a fresh thread anchored to a live item
ThreadAdd ==
    /\ revision < MaxOps
    /\ LET op == OpSeq[revision + 1] IN
       \E a \in Actors, t \in Threads, i \in Items :
           /\ CanMutate(a, "thread_add")
           /\ ~threads[t].active
           /\ i \in items
           /\ threads' = [threads EXCEPT ![t] =
               [active |-> TRUE, item |-> i, author |-> a, resolved |-> FALSE, comments |-> {t}]]
           /\ Commit(op, a, "thread_add", t, 0, 0, revision + 1)
           /\ UNCHANGED <<items, retiredItems, fieldVer, links, retiredLinks>>

\* _thread_reply: any board actor replies to an active thread with an unused comment id
ThreadReply ==
    /\ revision < MaxOps
    /\ LET op == OpSeq[revision + 1] IN
       \E a \in Actors, t \in Threads, c \in Comments :
           /\ CanMutate(a, "thread_reply")
           /\ threads[t].active
           /\ c \notin threads[t].comments
           /\ threads' = [threads EXCEPT ![t].comments = @ \cup {c}]
           /\ Commit(op, a, "thread_reply", t, 0, 0, revision + 1)
           /\ UNCHANGED <<items, retiredItems, fieldVer, links, retiredLinks>>

\* _thread_resolve + _same_actor: editors always allowed; members only if matching author (id, verified)
ThreadResolve ==
    /\ revision < MaxOps
    /\ LET op == OpSeq[revision + 1] IN
       \E a \in Actors, t \in Threads, r \in {TRUE, FALSE} :
           /\ CanMutate(a, "thread_resolve")
           /\ threads[t].active
           /\ (a.role /= "member" \/ SameActor(a, threads[t].author))
           /\ threads' = [threads EXCEPT ![t].resolved = r]
           /\ Commit(op, a, "thread_resolve", t, 0, 0, revision + 1)
           /\ UNCHANGED <<items, retiredItems, fieldVer, links, retiredLinks>>

\* _board_rename + _board_cas: editor renames board iff expected equals board revision
BoardRename ==
    /\ revision < MaxOps
    /\ LET op == OpSeq[revision + 1] IN
       \E a \in Actors, exp \in 0..MaxOps :
           /\ CanMutate(a, "board_rename")
           /\ exp = revision
           /\ Commit(op, a, "board_rename", "board", exp, revision, revision + 1)
           /\ UNCHANGED <<items, retiredItems, fieldVer, links, retiredLinks, threads>>

\* Terminal state once the operation budget is reached.
Done == revision = MaxOps /\ UNCHANGED vars

Next ==
    \/ Done
    \/ ItemAdd
    \/ ItemEdit
    \/ ItemRemove
    \/ LinkAdd
    \/ LinkRemove
    \/ ThreadAdd
    \/ ThreadReply
    \/ ThreadResolve
    \/ BoardRename

Spec == Init /\ [][Next]_vars

Bound == revision <= MaxOps

\* Every active link connects two live items.
InvLinksLive ==
    \A l \in Links :
        links[l].active =>
            /\ links[l].from \in items
            /\ links[l].to \in items

\* Live and retired sets stay disjoint so retired identifiers cannot be reused.
InvRetiredDisjoint ==
    /\ items \cap retiredItems = {}
    /\ \A l \in Links : ~(links[l].active /\ l \in retiredLinks)

\* Every active thread references a tracked item (live or retired) and keeps its root comment id.
InvThreadsAnchored ==
    \A t \in Threads :
        threads[t].active =>
            /\ threads[t].item \in (items \cup retiredItems)
            /\ t \in threads[t].comments

\* Field versions stay positive/bounded on live items, and every item_edit matched beforeVer.
InvFieldCAS ==
    /\ \A i \in Items, f \in Fields :
        i \in items => (fieldVer[i][f] >= 1 /\ fieldVer[i][f] <= revision)
    /\ \A op \in OpIds :
        receipts[op].kind = "item_edit" =>
            /\ receipts[op].expected = receipts[op].beforeVer
            /\ receipts[op].afterVer > receipts[op].beforeVer

\* Every item_remove and board_rename matched the board revision immediately prior to commit.
InvBoardCAS ==
    \A op \in OpIds :
        receipts[op].kind \in {"item_remove", "board_rename"} =>
            /\ receipts[op].expected = receipts[op].beforeVer
            /\ receipts[op].afterVer = receipts[op].beforeVer + 1

\* Members never commit non-comment ops, and member thread_resolve matches author (id, verified).
InvRoles ==
    \A op \in OpIds :
        receipts[op].kind /= "unused" =>
            /\ (receipts[op].actor.role = "member" => receipts[op].kind \in CommentOps)
            /\ (receipts[op].kind = "thread_resolve" /\ receipts[op].actor.role = "member" =>
                    SameActor(receipts[op].actor, threads[receipts[op].target].author))

UsedOps == {op \in OpIds : receipts[op].kind /= "unused"}

\* Revision equals the number of accepted operations filled sequentially across OpSeq.
InvRevisionReceipts ==
    /\ revision <= MaxOps
    /\ revision = Cardinality(UsedOps)
    /\ \A k \in 1..MaxOps :
        (k <= revision) <=> (receipts[OpSeq[k]].kind /= "unused")
====
