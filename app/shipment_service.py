"""Shipment creation shared by the single and bulk shipment screens."""
from .extensions import db
from .models import Courier, Order, Shipment, ShipmentHistory

SHIPPABLE_ORDER_STATUSES = ("confirmed", "preparing", "ready", "shipped")
MAX_TRACKING_LENGTH = 120


class ShipmentError(Exception):
    """Validation error with an Albanian message that is safe to show."""


def shippable_orders(business_id, order_ids=None):
    """Orders of this business that may get a (first) shipment."""
    has_shipment = db.session.query(Shipment.order_id).filter(Shipment.business_id == business_id)
    query = Order.query.filter(
        Order.business_id == business_id,
        Order.status.in_(SHIPPABLE_ORDER_STATUSES),
        ~Order.id.in_(has_shipment),
    )
    if order_ids is not None:
        query = query.filter(Order.id.in_(order_ids))
    return query.order_by(Order.created_at.desc()).all()


def active_courier(business_id, courier_id):
    try:
        courier_id = int(courier_id)
    except (TypeError, ValueError):
        return None
    return Courier.query.filter_by(id=courier_id, business_id=business_id, active=True).first()


def create_shipment(business_id, order, courier, tracking_number, notes=""):
    """Validate and add a shipment (flushed, not committed)."""
    if order is None or order.business_id != business_id:
        raise ShipmentError("Porosia nuk u gjet.")
    if courier is None or courier.business_id != business_id or not courier.active:
        raise ShipmentError("Zgjidhni një korrier aktiv.")
    if order.status not in SHIPPABLE_ORDER_STATUSES:
        raise ShipmentError("Porosia duhet të jetë e konfirmuar dhe jo e anuluar ose e kthyer.")
    tracking = (tracking_number or "").strip()
    if not tracking:
        raise ShipmentError("Numri i gjurmimit është i detyrueshëm.")
    if len(tracking) > MAX_TRACKING_LENGTH:
        raise ShipmentError("Numri i gjurmimit është shumë i gjatë.")
    if Shipment.query.filter_by(business_id=business_id, order_id=order.id).first():
        raise ShipmentError("Kjo porosi ka tashmë një dërgesë.")
    if Shipment.query.filter_by(business_id=business_id, courier_id=courier.id, tracking_number=tracking).first():
        raise ShipmentError("Ky numër gjurmimi përdoret tashmë.")
    shipment = Shipment(
        business_id=business_id, order_id=order.id, courier_id=courier.id,
        tracking_number=tracking, status="pending", notes=(notes or "").strip(),
    )
    db.session.add(shipment)
    db.session.flush()
    db.session.add(ShipmentHistory(shipment_id=shipment.id, status="pending", note="Dërgesa u krijua"))
    return shipment
