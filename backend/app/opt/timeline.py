"""OPT timeline date engine (PRD v1.3 section 6). Pure functions: no I/O, no LLM.

Symbols follow the PRD: P = program end date, R = DSO recommendation date,
S = offer start date, T_s / T_u = school / USCIS processing days, B = buffer.
Calendar days except where the reviewed UW policy (2026-11-16) gives business days: T_s (UW I-20
processing) and premium processing. "today" is the user's local date, passed in.
"""

from datetime import date, timedelta
from enum import Enum

from pydantic import BaseModel

from app.opt.business_days import add_business_days, subtract_business_days

# Federal rules (USCIS I-765 instructions). catalog/federal.yaml records the same numbers for sign-off;
# the content loader fails the deploy if the two ever disagree.
EARLIEST_FILING_DAYS_BEFORE_END = 90  # USCIS may receive the I-765 from P - 90
LATEST_FILING_DAYS_AFTER_END = 60  # ... until P + 60
FILING_DAYS_AFTER_RECOMMENDATION = 30  # ... and within 30 days of the SEVIS recommendation
# Product rules (PRD 6 / 8.4)
I20_REQUEST_LOOKBACK_DAYS = 120  # with an offer, N1 is not earlier than (P - 120) - T_s
TOO_EARLY_DAYS = 365  # more than this before P: only show when the window opens


class DueType(str, Enum):
    FEDERAL = "FEDERAL"
    SCHOOL = "SCHOOL"
    RECOMMENDED = "RECOMMENDED"
    EVENT_BASED = "EVENT_BASED"
    ESTIMATE = "ESTIMATE"
    USER_DECISION = "USER_DECISION"
    UNKNOWN = "UNKNOWN"


class DateState(str, Enum):
    USER_CONFIRMED = "USER_CONFIRMED"
    PARTIAL = "PARTIAL"
    UNKNOWN = "UNKNOWN"
    CONFLICT = "CONFLICT"


class Risk(str, Enum):
    AT_RISK = "AT_RISK"
    GAP_WARNING = "GAP_WARNING"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"
    WINDOW_CLOSED = "WINDOW_CLOSED"
    CONFLICT = "CONFLICT"
    SEVIS_DATE_UNCONFIRMED = "SEVIS_DATE_UNCONFIRMED"  # R taken from the OPT I-20 issue date
    INFO = "INFO"  # filed I-765: a later offer start does not replace the start date on the form


class WindowStatus(str, Enum):
    NOT_OPEN = "NOT_OPEN"  # before the filing window opens (P - 90)
    OPEN = "OPEN"  # window open, up to P
    AFTER_PROGRAM_END = "AFTER_PROGRAM_END"  # P + 1 .. window close (P + 60)
    CLOSED = "CLOSED"  # after the window closes


class StartPreference(str, Enum):
    ASAP = "ASAP"
    SPECIFIC_DATE = "SPECIFIC_DATE"
    NOT_SURE = "NOT_SURE"


class TimelineParams(BaseModel):
    """Policy values; in production they come from the reviewed UW Policy Pack, never hard-coded."""

    t_school: int  # T_s, business days
    t_uscis_standard: int  # T_u, calendar days
    t_uscis_premium: int  # T_u with premium processing, business days
    buffer: int  # B, calendar days
    school_window_open: date | None = None  # W_s; None = no data, constraint skipped
    school_request_deadline: date | None = None  # last day to request the OPT I-20 (UW: P + 40); None = no node


class TimelineInput(BaseModel):
    program_end: date  # P
    today: date
    has_offer: bool
    offer_start: date | None = None  # S
    dso_rec: date | None = None  # R: the date the DSO entered the recommendation in SEVIS
    i20_issue: date | None = None  # Date Issued on the OPT I-20; stands in for R until R is known
    i20_request: date | None = None
    uscis_receipt: date | None = None
    requested_start: date | None = None  # start date written on the filed I-765
    start_preference: StartPreference = StartPreference.NOT_SURE
    preferred_start: date | None = None
    premium: bool = False


class Node(BaseModel):
    id: str  # N1, N1b, N1d, N2 .. N7
    date: date | None
    due_type: DueType
    date_state: DateState


class TimelineResult(BaseModel):
    branch: str  # OFFER | NO_OFFER
    window: WindowStatus
    nodes: list[Node]
    risks: list[Risk]
    too_early: bool = False

    def node(self, node_id: str) -> Node:
        return next(n for n in self.nodes if n.id == node_id)


def _days(n: int) -> timedelta:
    return timedelta(days=n)


def filing_window(p: date) -> tuple[date, date]:
    """First and last day USCIS may receive the I-765, from the Program End Date alone."""
    return p - _days(EARLIEST_FILING_DAYS_BEFORE_END), p + _days(LATEST_FILING_DAYS_AFTER_END)


def latest_filing_date(p: date, r: date | None = None) -> date:
    """Last day USCIS may receive the I-765.

    P+60 from the program end date. When the DSO SEVIS recommendation date R is known,
    the deadline is the earlier of P+60 and R+30. Without R the date stays P+60, which is
    only a partial window: it can move earlier once R is entered, and it does not move
    earlier just because an I-20 issue date is on file.
    """
    closes = p + _days(LATEST_FILING_DAYS_AFTER_END)
    if r is None:
        return closes
    return min(closes, r + _days(FILING_DAYS_AFTER_RECOMMENDATION))


def window_status(p: date, today: date) -> WindowStatus:
    opens, closes = filing_window(p)
    if today < opens:
        return WindowStatus.NOT_OPEN
    if today <= p:
        return WindowStatus.OPEN
    if today <= closes:
        return WindowStatus.AFTER_PROGRAM_END
    return WindowStatus.CLOSED


def _sorted(nodes: list[Node]) -> list[Node]:
    # Dated nodes in date order; unknown dates keep their flow order at the end.
    return sorted(nodes, key=lambda n: (n.date is None, n.date or date.max))


def compute_timeline(inp: TimelineInput, params: TimelineParams) -> TimelineResult:
    p, today = inp.program_end, inp.today
    window_opens, window_closes = filing_window(p)
    # USCIS counts 30 days from the SEVIS date; without it, the I-20 issue date (same day or later) is
    # used and flagged, because the real deadline may be a few days earlier.
    r = inp.dso_rec or inp.i20_issue
    r_from_issue = inp.dso_rec is None and inp.i20_issue is not None
    filed = inp.uscis_receipt is not None
    branch = "OFFER" if inp.has_offer else "NO_OFFER"
    window = window_status(p, today)

    def result(nodes: list[Node], risks: list[Risk], too_early: bool = False) -> TimelineResult:
        return TimelineResult(branch=branch, window=window, nodes=_sorted(nodes), risks=risks, too_early=too_early)

    if inp.has_offer and inp.offer_start is None:
        raise ValueError("offer_start is required when has_offer is true")

    # PRD 8.4: window closed and nothing filed -> no timeline.
    if window == WindowStatus.CLOSED and not filed:
        return result([], [Risk.WINDOW_CLOSED])
    # PRD 6.2: starting on or before P is not post-completion OPT.
    if inp.has_offer and inp.offer_start <= p:
        return result([], [Risk.OUT_OF_SCOPE])

    risks: list[Risk] = [Risk.SEVIS_DATE_UNCONFIRMED] if r_from_issue else []
    r_state = DateState.USER_CONFIRMED if inp.dso_rec else DateState.PARTIAL

    r_deadline = r + _days(FILING_DAYS_AFTER_RECOMMENDATION) if r else None
    n2_date = max(window_opens, r) if r else window_opens
    n4_date = latest_filing_date(p, r)
    # PRD 8.4: no legal filing date exists, or R is after USCIS already received the filing.
    conflict = r is not None and (r_deadline < window_opens or (filed and r > inp.uscis_receipt))
    if conflict:
        risks.append(Risk.CONFLICT)

    # PRD 8.4: more than 12 months out -> only show when the filing window opens.
    if (p - today).days > TOO_EARLY_DAYS:
        n2 = Node(id="N2", date=window_opens, due_type=DueType.FEDERAL, date_state=DateState.PARTIAL)
        return result([n2], risks, too_early=True)

    t_uscis = params.t_uscis_premium if inp.premium else params.t_uscis_standard

    # N3: recommended filing date.
    if conflict:
        n3_date = None
    elif inp.has_offer:
        if inp.premium:
            n3_raw = subtract_business_days(inp.offer_start - _days(params.buffer), t_uscis)
        else:
            n3_raw = inp.offer_start - _days(t_uscis + params.buffer)
        n3_date = max(n3_raw, n2_date)
        if not filed and (n3_raw < n2_date or n3_raw < today):
            risks.append(Risk.AT_RISK)
    else:
        n3_date = max(n2_date, today)

    # N1: target date to request the OPT I-20 from the school.
    if n3_date is None:
        n1_date = None
    elif inp.has_offer:
        floors = [subtract_business_days(p - _days(I20_REQUEST_LOOKBACK_DAYS), params.t_school)]
        if params.school_window_open:
            floors.append(params.school_window_open)
        n1_date = max([subtract_business_days(n3_date, params.t_school), *floors])
    else:
        n1_date = subtract_business_days(window_opens, params.t_school)
        if params.school_window_open:
            n1_date = max(n1_date, params.school_window_open)
    deadline = params.school_request_deadline
    if n1_date and deadline:
        n1_date = min(n1_date, deadline)
    # PRD 8.4: a back-calculated date already in the past means the plan is late.
    i20_pending = r is None and inp.i20_request is None and not filed
    late = (inp.has_offer and n1_date and n1_date < today) or (deadline and deadline < today)
    if i20_pending and late and Risk.AT_RISK not in risks:
        risks.append(Risk.AT_RISK)
    if conflict:
        n1_state = DateState.CONFLICT
    elif params.school_window_open is None:
        n1_state = DateState.PARTIAL
    else:
        n1_state = r_state

    # N1b: when the OPT I-20 should arrive.
    if r:
        n1b = Node(id="N1b", date=inp.i20_issue or r, due_type=DueType.EVENT_BASED,
                   date_state=DateState.USER_CONFIRMED)
    else:
        requested = inp.i20_request or n1_date
        n1b = Node(
            id="N1b",
            date=add_business_days(requested, params.t_school) if requested else None,
            due_type=DueType.ESTIMATE,
            date_state=DateState.USER_CONFIRMED if inp.i20_request else DateState.PARTIAL,
        )

    # The I-765 needs the OPT I-20, so N3 can't come before the I-20 is expected (N1b).
    if not filed and n3_date and n1b.date and n1b.date > n3_date:
        n3_date = n1b.date
        if inp.has_offer and Risk.AT_RISK not in risks:
            risks.append(Risk.AT_RISK)

    # N5: start date written on the I-765. Once filed it is fixed (PRD 6.2: changing S later does not recompute it).
    if inp.has_offer and inp.offer_start > window_closes:
        risks.append(Risk.GAP_WARNING)
    if filed and inp.requested_start:
        n5_date = inp.requested_start
    elif inp.has_offer:
        n5_date = min(inp.offer_start, window_closes)
    elif inp.start_preference == StartPreference.ASAP:
        n5_date = min(max(p + _days(1), today), window_closes)
    elif inp.start_preference == StartPreference.SPECIFIC_DATE:
        if inp.preferred_start is None or not (p + _days(1) <= inp.preferred_start <= window_closes):
            raise ValueError(f"preferred_start must be between P + 1 and P + {LATEST_FILING_DAYS_AFTER_END}")
        n5_date = inp.preferred_start
    else:
        n5_date = None
    # PRD 6.2: after the I-765 is filed, changing the offer start does not recompute N5.
    # N5 stays the start date written on the form (requested_start). INFO tells the student that.
    if (
        filed
        and inp.requested_start is not None
        and inp.has_offer
        and inp.offer_start is not None
        and inp.offer_start != inp.requested_start
    ):
        risks.append(Risk.INFO)

    # N6: estimated EAD arrival; N7: earliest day the student can start working.
    filing_date = inp.uscis_receipt or n3_date
    if filing_date is None:
        n6_date = None
    elif inp.premium:
        n6_date = add_business_days(filing_date, t_uscis)
    else:
        n6_date = filing_date + _days(t_uscis)
    n7_date = max(d for d in (n5_date, n6_date) if d) if n5_date and n6_date else None

    conflict_state = DateState.CONFLICT if conflict else None
    nodes = [
        Node(id="N1", date=n1_date, due_type=DueType.RECOMMENDED, date_state=n1_state),
        n1b,
        *([Node(id="N1d", date=deadline, due_type=DueType.SCHOOL, date_state=DateState.USER_CONFIRMED)]
          if deadline else []),
        Node(id="N2", date=None if conflict else n2_date, due_type=DueType.FEDERAL,
             date_state=conflict_state or r_state),
        Node(id="N3", date=n3_date, due_type=DueType.RECOMMENDED, date_state=conflict_state or r_state),
        Node(id="N4", date=None if conflict else n4_date, due_type=DueType.FEDERAL,
             date_state=conflict_state or r_state),
        Node(id="N5", date=n5_date, due_type=DueType.USER_DECISION,
             date_state=DateState.USER_CONFIRMED if n5_date else DateState.UNKNOWN),
        Node(id="N6", date=n6_date, due_type=DueType.ESTIMATE,
             date_state=DateState.USER_CONFIRMED if filed else (DateState.PARTIAL if n6_date else DateState.UNKNOWN)),
        Node(id="N7", date=n7_date, due_type=DueType.EVENT_BASED,
             date_state=DateState.PARTIAL if n7_date else DateState.UNKNOWN),
    ]
    return result(nodes, risks)
