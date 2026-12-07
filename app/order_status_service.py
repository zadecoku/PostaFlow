"""Single source of truth for order status transitions.

Used by the order status route, bulk actions and shipment status updates so
that stock reservation/fulfilment, payment status and the activity log stay
consistent whichever screen changes the status.

Stock rules:
- cancelling an unshipped order releases its reservation;
- shipping fulfils the reservation exactly once (idempotent inventory references);
- marking an order "returned" never changes stock: returned goods are restocked
  only through the Returns module after physical receipt and approval.
"""
from .extensions import db
from .inventory_service import fulfill, release
from .models import OrderActivity


VALID_TRANSITIONS = {
    "new": {"confirmed", "cancelled"},
    "confirmed": {"preparing", "cancelled"},
    "preparing": {"ready", "cancelled"},
    "ready": {"shipped", "cancelled"},
    "shipped": {"delivered", "returned"},
    "delivered": {"returned"},
    "returned": set(),
    "cancelled": set(),
}
FORWARD_PATH = ("new", "confirmed", "preparing", "ready", "shipped", "delivered")
UNSHIPPED_STATUSES = {"new", "confirmed", "preparing", "ready"}


class OrderTransitionError(Exception):
    """A status change that is not allowed or cannot be applied to stock."""


def _record(order, previous, new, user_id, reason):
    db.session.add(OrderActivity(
        business_id=order.business_id,
        order_id=order.id,
        event_type="status_changed",
        previous_value=previous,
        new_value=new,
        user_id=user_id,
        reason=reason,
    ))


def transition(order, new_status, user_id, reason=None):
    """Apply one allowed transition. Returns True when the status changed."""
    if new_status == order.status:
        return False
    if new_status not in VALID_TRANSITIONS.get(order.status, set()):
        raise OrderTransitionError("Kalimi i statusit nuk është i autorizuar.")
    previous = order.status
    try:
        if new_status == "cancelled" and previous in UNSHIPPED_STATUSES:
            for item in order.items:
                release(order.business_id, item.product_id, item.quantity, user_id,
                        "order", order.id, variant_id=item.variant_id)
        if new_status == "shipped":
            for item in order.items:
                fulfill(order.business_id, item.product_id, item.quantity, user_id,
                        "order", order.id, variant_id=item.variant_id)
    except ValueError as exc:  # inventory invariants (Albanian messages)
        raise OrderTransitionError(str(exc)) from exc
    order.status = new_status
    if new_status == "delivered":
        order.payment_status = "collected"
    _record(order, previous, new_status, user_id, reason)
    return True


def advance_to(order, target, user_id, reason=None):
    """Walk forward along new → … → shipped → delivered until `target`.

    Used when a shipment status implies an order status (e.g. a shipment handed
    to the courier means the order is shipped). Already-reached targets are a
    no-op; cancelled/returned orders cannot be advanced.
    """
    if order.status not in FORWARD_PATH:
        raise OrderTransitionError("Porosia është e anuluar ose e kthyer dhe nuk mund të përparojë.")
    current_index = FORWARD_PATH.index(order.status)
    target_index = FORWARD_PATH.index(target)
    changed = False
    for status in FORWARD_PATH[current_index + 1:target_index + 1]:
        changed = transition(order, status, user_id, reason) or changed
    return changed


SHIPMENT_TO_ORDER = {
    "handed_to_courier": "shipped",
    "in_transit": "shipped",
    "delivered": "delivered",
}


def sync_order_with_shipment(shipment, shipment_status, user_id):
    """Advance the shipment's order to match a shipment status.

    Only forward movements to shipped/delivered are synchronised. Failed,
    cancelled and returned shipments do not change the order: returns and
    refunds are handled by the Returns module (partial returns keep the order
    delivered so that revenue is not reversed for the kept items).
    """
    target = SHIPMENT_TO_ORDER.get(shipment_status)
    if target is None:
        return False
    return advance_to(shipment.order, target, user_id,
                      reason=f"Sinkronizim nga dërgesa {shipment.tracking_number}")
