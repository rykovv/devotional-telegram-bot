import datetime as dt

import pytz

from db.base import Session
from db.subscriber import Subscriber
from db.subscription import Subscription
from utils.utils import get_logger, utc_offset_to_int
from actors.scheduler import catch_exceptions_decorator

SKIPPED_TIMEZONE_REFERENCE = 'America/Los_Angeles'

logger = get_logger()


def _current_utc_offset(timezone_str: str) -> int:
    """Compute the current UTC offset for a timezone as an integer.

    Returns offset in the format used by Subscription.utc_offset,
    e.g. -700 for UTC-7:00 (PDT), -800 for UTC-8:00 (PST).
    """
    tz = pytz.timezone(timezone_str)
    now_utc = pytz.utc.localize(dt.datetime.utcnow())
    now_local = now_utc.astimezone(tz)
    return utc_offset_to_int(now_local.isoformat()[-6:])


@catch_exceptions_decorator
def update_offsets():
    """Recalculate preferred_time_utc for all subscriptions based on
    the subscriber's current timezone UTC offset.

    Handles DST transitions automatically via pytz. Subscribers
    who skipped timezone selection are assumed to be in the
    America/Los_Angeles timezone (PST/PDT).

    Intended to run daily so that at most one delivery is off
    by an hour on a DST transition day.
    """
    session = Session()
    subscribers = session.query(Subscriber).all()

    updated = 0
    for subscriber in subscribers:
        if subscriber.time_zone is None:
            continue

        if subscriber.skipped_timezone():
            tz_str = SKIPPED_TIMEZONE_REFERENCE
        else:
            tz_str = subscriber.time_zone

        current_offset = _current_utc_offset(tz_str)

        for subscription in subscriber.subscriptions:
            if subscription.utc_offset != current_offset:
                subscription.update_utc_offset(current_offset)
                updated += 1

    if updated > 0:
        session.commit()
        logger.info(f'[TZKEEPER] Updated UTC offsets for {updated} subscription(s).')

    Session.remove()
