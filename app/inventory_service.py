from datetime import datetime, timezone

from flask import abort
from sqlalchemy import update
from sqlalchemy.orm import selectinload

from .extensions import db
from .models import InventoryMovement, Product, ProductVariant


def utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _target(business_id, product_id, variant_id=None):
    product = db.session.query(Product).filter(
        Product.id == product_id,
        Product.business_id == business_id,
    ).with_for_update().one_or_none()
    if not product or product.business_id != business_id:
        abort(403)
    if variant_id is None:
        return product
    variant = db.session.query(ProductVariant).filter(
        ProductVariant.id == variant_id,
        ProductVariant.business_id == business_id,
        ProductVariant.product_id == product_id,
    ).with_for_update().one_or_none()
    if not variant or variant.business_id != business_id or variant.product_id != product_id:
        abort(403)
    return variant


def _balances(target, variant_id=None):
    if variant_id is None:
        return target.stock_quantity, target.reserved_quantity
    return target.physical_stock, target.reserved_stock


def _set_physical(target, physical, variant_id=None):
    if variant_id is None:
        target.stock_quantity = physical
    else:
        target.physical_stock = physical


def _set_reserved(target, reserved, variant_id=None):
    if variant_id is None:
        target.reserved_quantity = reserved
    else:
        target.reserved_stock = reserved


def _record(business_id, product_id, variant_id, movement_type, quantity,
            previous_physical, new_physical, previous_reserved, new_reserved,
            user_id, reason, reference_type=None, reference_id=None):
    db.session.add(InventoryMovement(
        business_id=business_id,
        product_id=product_id,
        variant_id=variant_id,
        movement_type=movement_type,
        quantity=quantity,
        quantity_change=quantity if movement_type not in {"reservation_release", "order_fulfillment"} else (
            -quantity if movement_type == "order_fulfillment" else 0
        ),
        previous_physical=previous_physical,
        new_physical=new_physical,
        previous_reserved=previous_reserved,
        new_reserved=new_reserved,
        reference_type=reference_type,
        reference_id=str(reference_id) if reference_id is not None else None,
        user_id=user_id,
        reason=reason,
        created_at=utc_now(),
    ))


def _already_recorded(business_id, product_id, variant_id, movement_type, reference_type, reference_id):
    return InventoryMovement.query.filter(
        InventoryMovement.business_id == business_id,
        InventoryMovement.product_id == product_id,
        InventoryMovement.variant_id == variant_id,
        InventoryMovement.movement_type == movement_type,
        InventoryMovement.reference_type == reference_type,
        InventoryMovement.reference_id == str(reference_id),
    ).first() is not None


def reserve(business_id, product_id, quantity, user_id, reference_type, reference_id, variant_id=None, reason=None):
    if quantity <= 0:
        raise ValueError("Sasia e rezervimit duhet të jetë pozitive.")
    target = _target(business_id, product_id, variant_id)
    physical, reserved = _balances(target, variant_id)
    if _already_recorded(business_id, product_id, variant_id, "order_reservation", reference_type, reference_id):
        return
    available = physical - reserved
    if quantity > available:
        raise ValueError("Stoku i disponueshëm nuk mjafton.")
    new_reserved = reserved + quantity
    if variant_id is None:
        result = db.session.execute(
            update(Product).where(
                Product.id == product_id,
                Product.business_id == business_id,
                Product.stock_quantity == physical,
                Product.reserved_quantity == reserved,
            ).values(reserved_quantity=new_reserved).execution_options(synchronize_session=False)
        )
    else:
        result = db.session.execute(
            update(ProductVariant).where(
                ProductVariant.id == variant_id,
                ProductVariant.business_id == business_id,
                ProductVariant.product_id == product_id,
                ProductVariant.physical_stock == physical,
                ProductVariant.reserved_stock == reserved,
            ).values(reserved_stock=new_reserved).execution_options(synchronize_session=False)
        )
    if result.rowcount != 1:
        raise ValueError("Stoku u ndryshua ndërkohë. Provoni përsëri.")
    db.session.refresh(target)
    _record(business_id, product_id, variant_id, "order_reservation", quantity,
            physical, physical, reserved, new_reserved, user_id,
            reason or f"Rezervim për {reference_type} {reference_id}",
            reference_type, reference_id)
    db.session.flush()


def release(business_id, product_id, quantity, user_id, reference_type, reference_id, variant_id=None, reason=None):
    if quantity <= 0:
        raise ValueError("Sasia e lirimit duhet të jetë pozitive.")
    target = _target(business_id, product_id, variant_id)
    physical, reserved = _balances(target, variant_id)
    if _already_recorded(business_id, product_id, variant_id, "reservation_release", reference_type, reference_id):
        return
    if quantity > reserved:
        raise ValueError("Sasia e lirimit tejkalon rezervimin.")
    new_reserved = reserved - quantity
    if variant_id is None:
        result = db.session.execute(
            update(Product).where(
                Product.id == product_id,
                Product.business_id == business_id,
                Product.reserved_quantity == reserved,
                Product.stock_quantity == physical,
            ).values(reserved_quantity=new_reserved).execution_options(synchronize_session=False)
        )
    else:
        result = db.session.execute(
            update(ProductVariant).where(
                ProductVariant.id == variant_id,
                ProductVariant.reserved_stock == reserved,
                ProductVariant.physical_stock == physical,
            ).values(reserved_stock=new_reserved).execution_options(synchronize_session=False)
        )
    if result.rowcount != 1:
        raise ValueError("Rezervimi u ndryshua ndërkohë. Provoni përsëri.")
    db.session.refresh(target)
    _record(business_id, product_id, variant_id, "reservation_release", quantity,
            physical, physical, reserved, new_reserved, user_id,
            reason or f"Lirim rezervimi për {reference_type} {reference_id}",
            reference_type, reference_id)
    db.session.flush()


def fulfill(business_id, product_id, quantity, user_id, reference_type, reference_id, variant_id=None, reason=None):
    if quantity <= 0:
        raise ValueError("Sasia e përmbushjes duhet të jetë pozitive.")
    target = _target(business_id, product_id, variant_id)
    physical, reserved = _balances(target, variant_id)
    if _already_recorded(business_id, product_id, variant_id, "order_fulfillment", reference_type, reference_id):
        return
    if reserved == 0:
        return
    if quantity > reserved or quantity > physical:
        raise ValueError("Rezervimi ose stoku fizik nuk mjafton.")
    new_reserved = reserved - quantity
    new_physical = physical - quantity
    if variant_id is None:
        result = db.session.execute(
            update(Product).where(
                Product.id == product_id,
                Product.business_id == business_id,
                Product.stock_quantity == physical,
                Product.reserved_quantity == reserved,
            ).values(
                stock_quantity=new_physical,
                reserved_quantity=new_reserved,
            ).execution_options(synchronize_session=False)
        )
    else:
        result = db.session.execute(
            update(ProductVariant).where(
                ProductVariant.id == variant_id,
                ProductVariant.business_id == business_id,
                ProductVariant.physical_stock == physical,
                ProductVariant.reserved_stock == reserved,
            ).values(
                physical_stock=new_physical,
                reserved_stock=new_reserved,
            ).execution_options(synchronize_session=False)
        )
    if result.rowcount != 1:
        raise ValueError("Stoku u ndryshua ndërkohë. Provoni përsëri.")
    db.session.refresh(target)
    _record(business_id, product_id, variant_id, "order_fulfillment", quantity,
            physical, new_physical, reserved, new_reserved, user_id,
            reason or f"Përmbushje për {reference_type} {reference_id}",
            reference_type, reference_id)
    db.session.flush()


def adjust(business_id, product_id, physical_delta, reserved_delta, user_id, movement_type,
           reason, variant_id=None, reference_type=None, reference_id=None):
    target = _target(business_id, product_id, variant_id)
    physical, reserved = _balances(target, variant_id)
    new_physical = physical + physical_delta
    new_reserved = reserved + reserved_delta
    if new_physical < 0 or new_reserved < 0 or new_reserved > new_physical:
        raise ValueError("Rezervimi dhe stoku fizik nuk mund të jenë negativë; rezervimi nuk lejohet mbi stokun fizik.")
    if reference_type and reference_id and _already_recorded(
        business_id, product_id, variant_id, movement_type, reference_type, reference_id
    ):
        return
    if variant_id is None:
        result = db.session.execute(
            update(Product).where(
                Product.id == product_id,
                Product.business_id == business_id,
                Product.stock_quantity == physical,
                Product.reserved_quantity == reserved,
            ).values(
                stock_quantity=new_physical,
                reserved_quantity=new_reserved,
            ).execution_options(synchronize_session=False)
        )
    else:
        result = db.session.execute(
            update(ProductVariant).where(
                ProductVariant.id == variant_id,
                ProductVariant.business_id == business_id,
                ProductVariant.product_id == product_id,
                ProductVariant.physical_stock == physical,
                ProductVariant.reserved_stock == reserved,
            ).values(
                physical_stock=new_physical,
                reserved_stock=new_reserved,
            ).execution_options(synchronize_session=False)
        )
    if result.rowcount != 1:
        raise ValueError("Stoku u ndryshua ndërkohë. Provoni përsëri.")
    db.session.refresh(target)
    _record(business_id, product_id, variant_id, movement_type,
            abs(physical_delta) if physical_delta else abs(reserved_delta),
            physical, new_physical, reserved, new_reserved, user_id, reason,
            reference_type, reference_id)
    db.session.flush()


def stock_units(product):
    """Return the stock-tracking units of a product.

    Active variants are tracked individually; a product without active
    variants is tracked at product level. Each unit is a tuple of
    (variant_or_None, physical, reserved, minimum).
    """
    variants = [variant for variant in product.variants if variant.active]
    if variants:
        return [
            (variant, variant.physical_stock, variant.reserved_stock, variant.minimum_stock)
            for variant in variants
        ]
    return [(None, product.stock_quantity, product.reserved_quantity, product.minimum_stock)]


def unit_is_low(physical, reserved, minimum):
    return physical - reserved <= minimum


def low_stock_items(business_id):
    """Active stock units whose available stock (physical - reserved) is at or below minimum."""
    items = []
    products = (
        Product.query.options(selectinload(Product.variants))
        .filter_by(business_id=business_id, active=True)
        .order_by(Product.name)
        .all()
    )
    for product in products:
        for variant, physical, reserved, minimum in stock_units(product):
            if unit_is_low(physical, reserved, minimum):
                items.append({
                    "product": product,
                    "variant": variant,
                    "available": physical - reserved,
                    "minimum": minimum,
                })
    return items
