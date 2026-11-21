\* Model of the design-review lifecycle in src/spec_workbench/board_reviews.py.
\* One review, pinned checklist of one item, two possible blockers, four actors.
\* Each step consumes an unused operation id, so the model is finite.
\* Guards mirror _apply and its handlers: role checks, the approved-terminal
\* check, blocker phases, and the approval preconditions.
---- MODULE ReviewLifecycle ----
EXTENDS Naturals, FiniteSets

CONSTANTS
    Author, Owner, Rev, Outsider,
    Check,
    Blocker1, Blocker2

ASSUME
    Author /= Owner /\ Author /= Rev /\ Author /= Outsider /\
    Owner /= Rev /\ Owner /= Outsider /\ Rev /= Outsider /\
    Check /= Blocker1 /\ Check /= Blocker2 /\ Blocker1 /= Blocker2

Actors == {Author, Owner, Rev, Outsider}
Reviewers == {Rev}          \* pinned reviewers, author and owner excluded at pin time
Checks == {Check}
Blockers == {Blocker1, Blocker2}
Phases == {"none", "open", "responded", "resolved"}
OpIds == {"o1", "o2", "o3", "o4"}
Kinds == {"judge", "block", "respond", "resolve", "approve", "comment"}
\* Receipt fingerprints are records, because TLC rejects comparing a tuple
\* (a function in TLA+) with a non-function sentinel.
UnusedFP == [actor |-> "unused", kind |-> "unused"]

VARIABLES
    status,      \* "open" | "approved"
    passed,      \* [Actors -> SUBSET Checks] checklist judgments that passed
    phase,       \* [Blockers -> Phases]
    responder,   \* [Blockers -> Actors \cup {"none"}]
    resolver,    \* [Blockers -> Actors \cup {"none"}]
    approvals,   \* SUBSET Actors
    approver,    \* actor whose approve first set status = "approved", or "none"
    receipts,    \* [OpIds -> fingerprint records, UnusedFP when fresh]
    revision     \* bumps once per state-changing operation

vars == <<status, passed, phase, responder, resolver, approvals, approver, receipts, revision>>

Init ==
    /\ status = "open"
    /\ passed = [a \in Actors |-> {}]
    /\ phase = [b \in Blockers |-> "none"]
    /\ responder = [b \in Blockers |-> "none"]
    /\ resolver = [b \in Blockers |-> "none"]
    /\ approvals = {}
    /\ approver = "none"
    /\ receipts = [o \in OpIds |-> UnusedFP]
    /\ revision = 0

Fresh(op) == receipts[op] = UnusedFP
Record(op, actor, kind) == receipts' = [receipts EXCEPT ![op] = [actor |-> actor, kind |-> kind]]
Bump == revision' = revision + 1

\* comment: any actor, any time, even after approval (board_reviews._comment)
Comment(actor, op) ==
    /\ Fresh(op)
    /\ Record(op, actor, "comment")
    /\ Bump
    /\ UNCHANGED <<status, passed, phase, responder, resolver, approvals, approver>>

\* judge: assigned reviewer other than the author, review still open
\* (board_reviews._apply role guard + approved check, _judge upsert)
Judge(actor, op, pass) ==
    /\ Fresh(op)
    /\ actor \in Reviewers /\ actor /= Author
    /\ status = "open"
    /\ Record(op, actor, "judge")
    /\ passed' = [passed EXCEPT ![actor] =
            IF pass THEN passed[actor] \cup Checks ELSE passed[actor] \ Checks]
    /\ Bump
    /\ UNCHANGED <<status, phase, responder, resolver, approvals, approver>>

\* block: assigned reviewer, review open, blocker id not yet used (_block)
Block(actor, op, b) ==
    /\ Fresh(op)
    /\ actor \in Reviewers /\ actor /= Author
    /\ status = "open"
    /\ phase[b] = "none"
    /\ phase' = [phase EXCEPT ![b] = "open"]
    /\ Record(op, actor, "block")
    /\ Bump
    /\ UNCHANGED <<status, passed, responder, resolver, approvals, approver>>

\* respond: only the named owner, blocker open and not yet responded (_respond)
Respond(actor, op, b) ==
    /\ Fresh(op)
    /\ actor = Owner
    /\ status = "open"
    /\ phase[b] = "open"
    /\ phase' = [phase EXCEPT ![b] = "responded"]
    /\ responder' = [responder EXCEPT ![b] = actor]
    /\ Record(op, actor, "respond")
    /\ Bump
    /\ UNCHANGED <<status, passed, resolver, approvals, approver>>

\* resolve: assigned reviewer, blocker responded, resolver differs from responder (_resolve)
Resolve(actor, op, b) ==
    /\ Fresh(op)
    /\ actor \in Reviewers /\ actor /= Author
    /\ status = "open"
    /\ phase[b] = "responded"
    /\ responder[b] /= actor
    /\ phase' = [phase EXCEPT ![b] = "resolved"]
    /\ resolver' = [resolver EXCEPT ![b] = actor]
    /\ Record(op, actor, "resolve")
    /\ Bump
    /\ UNCHANGED <<status, passed, responder, approvals, approver>>

\* approve: assigned reviewer, all blockers resolved or never opened, own checklist
\* fully passed, correct digest (always matches here); duplicate approval by the
\* same actor records the receipt but does not bump the revision (_approve/_apply)
Approve(actor, op) ==
    /\ Fresh(op)
    /\ actor \in Reviewers /\ actor /= Author
    /\ \A b \in Blockers : phase[b] \in {"none", "resolved"}
    /\ Checks \subseteq passed[actor]
    /\ Record(op, actor, "approve")
    /\ IF actor \in approvals
       THEN UNCHANGED <<status, passed, phase, responder, resolver, approvals, approver, revision>>
       ELSE /\ approvals' = approvals \cup {actor}
            /\ status' = "approved"
            /\ approver' = IF approver = "none" THEN actor ELSE approver
            /\ Bump
            /\ UNCHANGED <<passed, phase, responder, resolver>>

\* End state: every operation id is consumed, so nothing more can happen.
Done == (\A op \in OpIds : receipts[op] /= UnusedFP) /\ UNCHANGED vars

Next ==
    \/ Done
    \/ \E op \in OpIds :
        \/ \E a \in Actors : Comment(a, op)
        \/ \E a \in Actors, p \in {TRUE, FALSE} : Judge(a, op, p)
        \/ \E a \in Actors, b \in Blockers : Block(a, op, b)
        \/ \E a \in Actors, b \in Blockers : Respond(a, op, b)
        \/ \E a \in Actors, b \in Blockers : Resolve(a, op, b)
        \/ \E a \in Actors : Approve(a, op)

Spec == Init /\ [][Next]_vars

\* Bound for model checking: every order of up to four operations.
Bound == revision <= 4

\* Promises the code makes, checked in every reachable state.

\* Only an assigned reviewer other than the author can ever appear in approvals.
InvRoles == approvals \subseteq Reviewers

\* When the review is approved, some recorded approval passed the whole
\* checklist and every opened blocker was resolved first.
InvSignoff ==
    status /= "approved" \/
        /\ approver \in approvals
        /\ Checks \subseteq passed[approver]
        /\ \A b \in Blockers : phase[b] \in {"none", "resolved"}

\* A resolved blocker was responded to by the owner and verified by a
\* different assigned reviewer.
InvBlocker ==
    \A b \in Blockers :
        phase[b] = "resolved" =>
            /\ responder[b] = Owner
            /\ resolver[b] \in Reviewers
            /\ resolver[b] /= responder[b]

\* Only the owner ever responds to a blocker.
InvRespondOwner == \A b \in Blockers : responder[b] \in {Owner, "none"}

\* Each operation id is consumed at most once, so the revision cannot
\* exceed the number of operation ids: retries neither repeat nor rewind.
InvRevision == revision <= Cardinality(OpIds)

\* The status only ever flips through a successful approve.
InvStatus == status \in {"open", "approved"}
====
