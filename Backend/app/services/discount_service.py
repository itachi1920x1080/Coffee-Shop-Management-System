from datetime import date

from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload

from app.models.discount import Discount
from app.models.menu import Menu


ACTION_COLOR_CODE = "ACTION_COLOR"
ACTION_COLOR_DISCOUNT = 50.0


class MultipleActiveDiscountsError(ValueError):
    pass


def calculate_discount_amount(
    original_price: float,
    discount_value: float,
    discount_unit: str,
) -> float:
    if original_price <= 0:
        return 0.0

    amount = (
        original_price * discount_value / 100
        if discount_unit == "percentage"
        else discount_value
    )
    return round(min(original_price, max(0.0, amount)), 2)


def _effective_scope(discount: Discount) -> str:
    if discount.target_type in ("seasonal", "buy_x_get_y"):
        return discount.scope_type or "all_products"
    return discount.target_type


def _specificity(discount: Discount) -> int:
    return {"all_products": 1, "categories": 2, "products": 3}.get(
        _effective_scope(discount),
        1,
    )


def discount_targets_menu(
    discount: Discount,
    menu_id: int,
    category_id: int,
) -> bool:
    scope = _effective_scope(discount)
    if scope == "all_products":
        return True
    if scope == "categories":
        return category_id in set(discount.category_ids)
    if scope == "products":
        targeted_ids = set(discount.menu_ids)
        if not targeted_ids and discount.menu_id is not None:
            targeted_ids.add(discount.menu_id)
        return menu_id in targeted_ids
    return False


def get_live_discounts(db: Session, on_date: date | None = None) -> list[Discount]:
    current_date = on_date or date.today()
    return (
        db.query(Discount)
        .options(
            selectinload(Discount.category_targets),
            selectinload(Discount.product_targets),
        )
        .filter(
            Discount.is_active.is_(True),
            Discount.start_date <= current_date,
            Discount.end_date >= current_date,
        )
        .order_by(Discount.id.asc())
        .all()
    )


def get_active_discount_map(
    db: Session,
    menu_ids: list[int],
    on_date: date | None = None,
) -> dict[int, Discount]:
    unique_menu_ids = set(menu_ids)
    if not unique_menu_ids:
        return {}

    menus = (
        db.query(Menu)
        .filter(Menu.id.in_(unique_menu_ids))
        .all()
    )
    discounts = get_live_discounts(db, on_date)
    effective_discounts: dict[int, Discount] = {}

    for menu in menus:
        candidates = [
            discount
            for discount in discounts
            if discount.discount_code is None
            and discount.target_type != "buy_x_get_y"
            and not discount.minimum_purchase
            and discount.maximum_discount is None
            and discount_targets_menu(discount, menu.id, menu.category_id)
        ]
        if not candidates:
            continue
        effective_discounts[menu.id] = min(
            candidates,
            key=lambda discount: (
                -calculate_discount_amount(
                    float(menu.price),
                    discount.discount_value,
                    discount.discount_unit,
                ),
                -_specificity(discount),
                discount.id,
            ),
        )
    return effective_discounts


def get_promotion_preview_menu_ids(
    db: Session,
    menu_ids: list[int],
    on_date: date | None = None,
) -> set[int]:
    unique_menu_ids = set(menu_ids)
    if not unique_menu_ids:
        return set()

    menus = (
        db.query(Menu)
        .filter(Menu.id.in_(unique_menu_ids))
        .all()
    )
    discounts = get_live_discounts(db, on_date)
    return {
        menu.id
        for menu in menus
        if any(
            discount_targets_menu(discount, menu.id, menu.category_id)
            for discount in discounts
        )
    }


def menu_price_fields(menu: Menu, discount: Discount | None) -> dict:
    original_price = round(float(menu.price), 2)
    if discount is None:
        return {
            "final_price": original_price,
            "discount_amount": 0.0,
            "discount_id": None,
            "discount_name": None,
            "discount_type": None,
            "discount_value": None,
            "discount_unit": None,
            "discount_target_type": None,
        }

    discount_amount = calculate_discount_amount(
        original_price,
        discount.discount_value,
        discount.discount_unit,
    )
    return {
        "final_price": round(max(0.0, original_price - discount_amount), 2),
        "discount_amount": discount_amount,
        "discount_id": discount.id,
        "discount_name": discount.name,
        "discount_type": discount.discount_type,
        "discount_value": discount.discount_value,
        "discount_unit": discount.discount_unit,
        "discount_target_type": discount.target_type,
    }


def _cap_line_discounts(
    line_discounts: dict[int, float],
    maximum_discount: float | None,
) -> dict[int, float]:
    rounded = {menu_id: round(amount, 2) for menu_id, amount in line_discounts.items()}
    total = round(sum(rounded.values()), 2)
    if maximum_discount is None or total <= maximum_discount:
        return rounded

    capped_total = round(maximum_discount, 2)
    scale = capped_total / total
    menu_ids = list(rounded)
    capped = {}
    allocated = 0.0
    for menu_id in menu_ids[:-1]:
        capped[menu_id] = round(rounded[menu_id] * scale, 2)
        allocated += capped[menu_id]
    if menu_ids:
        capped[menu_ids[-1]] = round(max(0.0, capped_total - allocated), 2)
    return capped


def _promotion_result(
    discount: Discount,
    menus_by_id: dict[int, Menu],
    quantities_by_menu: dict[int, int],
) -> dict[int, dict]:
    eligible = [
        menus_by_id[menu_id]
        for menu_id in quantities_by_menu
        if menu_id in menus_by_id
        and discount_targets_menu(
            discount,
            menu_id,
            menus_by_id[menu_id].category_id,
        )
    ]
    if discount.target_type == "buy_x_get_y":
        eligible_units = sorted(
            (
                (float(menu.price), menu.id)
                for menu in eligible
                for _ in range(quantities_by_menu[menu.id])
            ),
            key=lambda unit: (unit[0], unit[1]),
        )
        group_size = discount.buy_quantity + discount.get_quantity
        free_count = (len(eligible_units) // group_size) * discount.get_quantity
        line_discounts: dict[int, float] = {}
        remaining_free = free_count
        for _, menu_id in eligible_units:
            if remaining_free <= 0:
                break
            line_discounts[menu_id] = line_discounts.get(menu_id, 0.0) + float(
                menus_by_id[menu_id].price
            )
            remaining_free -= 1
        line_discounts = _cap_line_discounts(
            line_discounts,
            discount.maximum_discount,
        )
        return {
            menu_id: {
                "discount_amount": amount,
                "discount_name": discount.name,
                "discount_type": "buy_x_get_y",
                "discount_value": float(discount.get_quantity),
                "discount_unit": "free_items",
            }
            for menu_id, amount in line_discounts.items()
            if amount > 0
        }

    line_discounts = {
        menu.id: calculate_discount_amount(
            float(menu.price),
            discount.discount_value,
            discount.discount_unit,
        ) * quantities_by_menu[menu.id]
        for menu in eligible
    }
    line_discounts = _cap_line_discounts(
        line_discounts,
        discount.maximum_discount,
    )
    return {
        menu_id: {
            "discount_amount": amount,
            "discount_name": discount.name,
            "discount_type": discount.discount_type,
            "discount_value": discount.discount_value,
            "discount_unit": discount.discount_unit,
        }
        for menu_id, amount in line_discounts.items()
        if amount > 0
    }


def calculate_order_discounts(
    db: Session,
    menus_by_id: dict[int, Menu],
    quantities_by_menu: dict[int, int],
    gross_product_subtotal: float,
    promotion_code: str | None = None,
    booking_total: float = 0.0,
    on_date: date | None = None,
) -> dict:
    normalized_code = promotion_code.strip().upper() if promotion_code else None
    if normalized_code == ACTION_COLOR_CODE:
        return {
            "item_discounts": {},
            "order_discount_amount": round(
                min(ACTION_COLOR_DISCOUNT, gross_product_subtotal + booking_total),
                2,
            ),
            "promotion_name": "Action Color",
            "promotion_code": ACTION_COLOR_CODE,
        }

    discounts = get_live_discounts(db, on_date)
    if normalized_code:
        code_discounts = [
            discount
            for discount in discounts
            if discount.discount_code == normalized_code
        ]
        if not code_discounts:
            raise ValueError("This discount code is invalid, inactive, or expired.")
        candidates = code_discounts
    else:
        candidates = [
            discount for discount in discounts if discount.discount_code is None
        ]

    eligible_results = []
    for discount in candidates:
        result = _promotion_result(discount, menus_by_id, quantities_by_menu)
        if not result:
            continue
        if (
            discount.minimum_purchase is not None
            and gross_product_subtotal < discount.minimum_purchase
        ):
            continue
        savings = round(
            sum(line["discount_amount"] for line in result.values()),
            2,
        )
        if savings <= 0:
            continue
        eligible_results.append((discount, result, savings))

    if normalized_code and not eligible_results:
        raise ValueError("This discount code does not apply to this order.")
    if not eligible_results:
        return {
            "item_discounts": {},
            "order_discount_amount": 0.0,
            "promotion_name": None,
            "promotion_code": None,
        }

    selected_discount, item_discounts, _ = min(
        eligible_results,
        key=lambda candidate: (
            -candidate[2],
            -_specificity(candidate[0]),
            candidate[0].id,
        ),
    )
    return {
        "item_discounts": item_discounts,
        "order_discount_amount": 0.0,
        "promotion_name": selected_discount.name,
        "promotion_code": selected_discount.discount_code,
    }
