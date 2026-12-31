import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta

from sqlalchemy import func, or_

from app.db.database import SessionLocal, engine
from app.models.booking import Room
from app.models.category import Category
from app.models.discount import Discount
from app.models.inventory import Inventory
from app.models.menu import Menu
from app.models.table import Table
from app.models.workspace import Building, Floor, SofaArea
from app.services.menu_image_service import generate_product_image


CATEGORIES = (
    ("Hot Coffee", "Espresso-based hot coffee.", "☕"),
    ("Iced Coffee", "Chilled espresso and brewed coffee.", "🧊"),
    ("Tea & Matcha", "Tea, matcha, and milk tea.", "🍵"),
    ("Non-Coffee", "Coffee-free hot and cold drinks.", "🥛"),
    ("Smoothies & Frappe", "Blended fruit drinks and frappes.", "🥤"),
    ("Bakery", "Freshly baked pastries and breads.", "🥐"),
    ("Breakfast", "Breakfast plates and morning favorites.", "🍳"),
    ("Sandwiches & Snacks", "Sandwiches and savory cafe snacks.", "🥪"),
    ("Desserts", "Cakes and sweet treats.", "🍰"),
)

PRODUCTS = (
    ("CF-HOT-001", "Espresso", "Hot Coffee", 1.50, "A rich single shot of espresso made with locally roasted Arabica beans."),
    ("CF-HOT-002", "Double Espresso", "Hot Coffee", 2.00, "Two concentrated espresso shots with a smooth crema."),
    ("CF-HOT-003", "Americano", "Hot Coffee", 2.00, "Espresso lengthened with hot water for a clean, balanced cup."),
    ("CF-HOT-004", "Cappuccino", "Hot Coffee", 2.75, "Espresso with steamed milk and a generous layer of foam."),
    ("CF-HOT-005", "Cafe Latte", "Hot Coffee", 3.00, "Espresso blended with silky steamed milk."),
    ("CF-HOT-006", "Flat White", "Hot Coffee", 3.00, "Double espresso finished with finely textured milk."),
    ("CF-HOT-007", "Mocha", "Hot Coffee", 3.50, "Espresso, chocolate, and steamed milk topped with cocoa."),
    ("CF-HOT-008", "Caramel Macchiato", "Hot Coffee", 3.75, "Vanilla milk marked with espresso and finished with caramel."),
    ("CF-ICE-001", "Iced Americano", "Iced Coffee", 2.25, "Espresso and chilled water poured over ice."),
    ("CF-ICE-002", "Iced Latte", "Iced Coffee", 3.25, "Espresso and cold milk served over ice."),
    ("CF-ICE-003", "Iced Caramel Macchiato", "Iced Coffee", 3.75, "Cold milk, espresso, vanilla, and caramel over ice."),
    ("CF-ICE-004", "Cold Brew", "Iced Coffee", 3.00, "Slow-steeped coffee served chilled for a smooth finish."),
    ("CF-ICE-005", "Iced Mocha", "Iced Coffee", 3.75, "Chilled espresso, chocolate, and milk over ice."),
    ("CF-ICE-006", "Vietnamese Iced Coffee", "Iced Coffee", 2.75, "Strong coffee poured over sweetened condensed milk and ice."),
    ("CF-ICE-007", "Iced Spanish Latte", "Iced Coffee", 3.50, "Espresso, fresh milk, and condensed milk over ice."),
    ("CF-ICE-008", "Coconut Iced Coffee", "Iced Coffee", 3.75, "Espresso layered with creamy coconut milk over ice."),
    ("CF-TEA-001", "Matcha Latte", "Tea & Matcha", 3.50, "Japanese green tea blended with steamed milk."),
    ("CF-TEA-002", "Iced Matcha Latte", "Tea & Matcha", 3.75, "Stone-ground matcha shaken with cold milk and ice."),
    ("CF-TEA-003", "Khmer Green Tea", "Tea & Matcha", 2.25, "Fragrant green tea brewed fresh and served hot."),
    ("CF-TEA-004", "Earl Grey Tea", "Tea & Matcha", 2.25, "Black tea scented with bergamot and served hot."),
    ("CF-TEA-005", "Jasmine Tea", "Tea & Matcha", 2.25, "Light green tea infused with jasmine blossoms."),
    ("CF-TEA-006", "Thai Milk Tea", "Tea & Matcha", 3.00, "Spiced Thai tea with milk, served over ice."),
    ("CF-NC-001", "Hot Chocolate", "Non-Coffee", 3.00, "Steamed milk and cocoa topped with a light chocolate finish."),
    ("CF-NC-002", "Iced Chocolate", "Non-Coffee", 3.25, "Chocolate and cold milk served over ice."),
    ("CF-NC-003", "Vanilla Milk", "Non-Coffee", 2.75, "Chilled fresh milk lightly sweetened with vanilla."),
    ("CF-NC-004", "Honey Lemon", "Non-Coffee", 2.50, "Fresh lemon and honey served warm or over ice."),
    ("CF-NC-005", "Strawberry Milk", "Non-Coffee", 3.00, "Cold milk blended with ripe strawberry puree."),
    ("CF-SM-001", "Mango Smoothie", "Smoothies & Frappe", 3.50, "Ripe mango blended with yogurt and ice."),
    ("CF-SM-002", "Strawberry Smoothie", "Smoothies & Frappe", 3.50, "Strawberries blended with yogurt for a fruity refreshment."),
    ("CF-SM-003", "Banana Smoothie", "Smoothies & Frappe", 3.25, "Banana blended with milk and yogurt."),
    ("CF-SM-004", "Chocolate Frappe", "Smoothies & Frappe", 3.75, "Blended chocolate, milk, and ice topped with cream."),
    ("CF-SM-005", "Coffee Frappe", "Smoothies & Frappe", 3.75, "Coffee and milk blended with ice for a creamy finish."),
    ("CF-SM-006", "Matcha Frappe", "Smoothies & Frappe", 3.75, "Matcha and milk blended with ice until smooth."),
    ("CF-BAK-001", "Butter Croissant", "Bakery", 2.25, "Flaky, buttery croissant baked until golden."),
    ("CF-BAK-002", "Chocolate Croissant", "Bakery", 2.75, "Buttery pastry filled with dark chocolate."),
    ("CF-BAK-003", "Blueberry Muffin", "Bakery", 2.50, "Soft bakery muffin with blueberries throughout."),
    ("CF-BAK-004", "Banana Bread", "Bakery", 2.50, "Moist banana loaf with a gently toasted crust."),
    ("CF-BAK-005", "Cinnamon Roll", "Bakery", 2.75, "Soft rolled pastry with cinnamon sugar and light icing."),
    ("CF-BRK-001", "Khmer Breakfast Set", "Breakfast", 5.50, "A cafe breakfast plate with eggs, toast, and seasonal fruit."),
    ("CF-BRK-002", "Egg & Cheese Croissant", "Breakfast", 4.25, "Warm croissant filled with egg and melted cheese."),
    ("CF-BRK-003", "Avocado Toast", "Breakfast", 4.75, "Toasted sourdough topped with seasoned avocado and tomato."),
    ("CF-BRK-004", "Pancake Stack", "Breakfast", 4.50, "Fluffy pancakes served with butter and seasonal fruit."),
    ("CF-SN-001", "Chicken Sandwich", "Sandwiches & Snacks", 4.75, "Grilled chicken, lettuce, tomato, and house dressing on toasted bread."),
    ("CF-SN-002", "Tuna Sandwich", "Sandwiches & Snacks", 4.50, "Tuna salad with crisp greens on freshly toasted bread."),
    ("CF-SN-003", "Ham & Cheese Toastie", "Sandwiches & Snacks", 4.25, "Toasted sandwich with ham and melted cheese."),
    ("CF-SN-004", "French Fries", "Sandwiches & Snacks", 2.75, "Crispy golden fries served with a house dipping sauce."),
    ("CF-DES-001", "New York Cheesecake", "Desserts", 3.75, "Creamy baked cheesecake on a buttery biscuit base."),
    ("CF-DES-002", "Chocolate Brownie", "Desserts", 2.75, "Dense chocolate brownie with a soft, fudgy center."),
    ("CF-DES-003", "Tiramisu", "Desserts", 4.00, "Coffee-soaked sponge layered with mascarpone cream."),
    ("CF-DES-004", "Mango Sticky Rice", "Desserts", 3.50, "Sweet sticky rice with ripe mango and coconut cream."),
)

INVENTORY = (
    ("Arabica Coffee Beans", "Coffee Beans", 12, "kg", 3),
    ("Robusta Coffee Beans", "Coffee Beans", 8, "kg", 2),
    ("Fresh Milk", "Dairy", 30, "L", 8),
    ("Oat Milk", "Dairy", 12, "L", 3),
    ("Condensed Milk", "Dairy", 10, "kg", 2),
    ("Whipping Cream", "Dairy", 6, "L", 2),
    ("Matcha Powder", "Tea", 2, "kg", 0.5),
    ("Jasmine Green Tea", "Tea", 3, "kg", 0.5),
    ("Earl Grey Tea", "Tea", 2, "kg", 0.5),
    ("Chocolate Syrup", "Syrups", 5, "L", 1),
    ("Vanilla Syrup", "Syrups", 4, "L", 1),
    ("Caramel Syrup", "Syrups", 4, "L", 1),
    ("Honey", "Syrups", 3, "kg", 1),
    ("White Sugar", "Dry Goods", 15, "kg", 4),
    ("Cocoa Powder", "Dry Goods", 3, "kg", 1),
    ("Ice", "Cold Storage", 40, "kg", 10),
    ("Fresh Mango", "Produce", 12, "kg", 4),
    ("Strawberries", "Produce", 5, "kg", 2),
    ("Bananas", "Produce", 8, "kg", 3),
    ("Fresh Lemons", "Produce", 5, "kg", 2),
    ("Croissants", "Bakery", 36, "pcs", 12),
    ("Sourdough Bread", "Bakery", 20, "loaves", 5),
    ("Chicken Breast", "Kitchen", 10, "kg", 3),
    ("Cheddar Cheese", "Kitchen", 5, "kg", 2),
    ("French Fries", "Kitchen", 12, "kg", 4),
)

TABLES = (
    ("Table 11", 2, "Ground Floor"),
    ("Table 12", 4, "Ground Floor"),
    ("Table 13", 2, "Ground Floor"),
    ("Table 14", 4, "Floor 2"),
    ("Table 15", 4, "Floor 2"),
    ("Table 16", 2, "Floor 3"),
    ("Table 17", 4, "Floor 3"),
    ("Table 18", 4, "Floor 4"),
    ("Table 19", 2, "Floor 5"),
    ("Table 20", 6, "Floor 5"),
)

PROMOTIONS = (
    ("Iced Latte Feature", "Iced Latte", 10, "percentage", "10% off Iced Latte."),
    ("Matcha Feature", "Iced Matcha Latte", 10, "percentage", "10% off Iced Matcha Latte."),
    ("Cold Brew Feature", "Cold Brew", 0.50, "fixed", "$0.50 off Cold Brew."),
    ("Croissant Pairing", "Butter Croissant", 10, "percentage", "10% off a Butter Croissant."),
    ("Mango Smoothie Feature", "Mango Smoothie", 10, "percentage", "10% off Mango Smoothie."),
)


def _matching_menu(db, code, name):
    return (
        db.query(Menu)
        .filter(or_(Menu.code == code, func.lower(Menu.name) == name.lower()))
        .first()
    )


def _existing_counts(db):
    return {
        "categories": db.query(Category).count(),
        "products": db.query(Menu).count(),
        "inventory": db.query(Inventory).count(),
        "tables": db.query(Table).count(),
        "floors": db.query(Floor).count(),
        "rooms": db.query(Room).count(),
        "sofas": db.query(SofaArea).count(),
        "buildings": db.query(Building).count(),
        "discounts": db.query(Discount).count(),
    }


def _prepare_product_images(products):
    generated = {}
    with ThreadPoolExecutor(max_workers=4) as executor:
        tasks = {
            executor.submit(
                generate_product_image,
                name,
                description,
                file_stem=code,
            ): code
            for code, name, _category, _price, description in products
        }
        for task in as_completed(tasks):
            generated[tasks[task]] = task.result()
    return generated


def seed(apply_changes):
    host = engine.url.host or ""
    if not host.lower().endswith(".neon.tech"):
        raise SystemExit("Refusing to run: DATABASE_URL must point to Neon.")

    with SessionLocal() as db:
        existing = _existing_counts(db)
        missing_products = [
            row for row in PRODUCTS if _matching_menu(db, row[0], row[1]) is None
        ]
        missing_categories = [
            row for row in CATEGORIES
            if db.query(Category.id).filter(func.lower(Category.name) == row[0].lower()).first() is None
        ]
        missing_inventory = [
            row for row in INVENTORY
            if db.query(Inventory.id).filter(func.lower(Inventory.item_name) == row[0].lower()).first() is None
        ]
        missing_tables = [
            row for row in TABLES
            if db.query(Table.id).filter(Table.number == row[0]).first() is None
        ]
        missing_promotions = [
            row for row in PROMOTIONS
            if db.query(Discount.id).filter(Discount.name == row[0]).first() is None
        ]

        print({
            "mode": "apply" if apply_changes else "dry-run",
            "existing": existing,
            "planned_insertions": {
                "categories": len(missing_categories),
                "products": len(missing_products),
                "inventory": len(missing_inventory),
                "tables": len(missing_tables),
                "promotions": len(missing_promotions),
            },
            "preserved_existing_products": existing["products"],
            "existing_workspace_records_preserved": {
                "buildings": existing["buildings"],
                "floors": existing["floors"],
                "rooms": existing["rooms"],
                "sofa_areas": existing["sofas"],
            },
            "customers_users_orders_deleted_or_created": 0,
        })
        if not apply_changes:
            return
        if input("Type SEED to insert only the listed missing records: ").strip() != "SEED":
            print("No changes made.")
            return

    image_paths = _prepare_product_images(missing_products) if missing_products else {}
    today = date.today()
    inserted = {"categories": 0, "products": 0, "inventory": 0, "tables": 0, "promotions": 0}

    with SessionLocal() as db:
        with db.begin():
            category_map = {}
            for name, description, icon in CATEGORIES:
                category = db.query(Category).filter(func.lower(Category.name) == name.lower()).first()
                if category is None:
                    category = Category(name=name, description=description, icon=icon, status="Active")
                    db.add(category)
                    db.flush()
                    inserted["categories"] += 1
                category_map[name] = category.id

            for code, name, category_name, price, description in PRODUCTS:
                if _matching_menu(db, code, name):
                    continue
                db.add(
                    Menu(
                        code=code,
                        name=name,
                        category_id=category_map[category_name],
                        price=price,
                        description=description,
                        image=image_paths[code],
                        status=True,
                    )
                )
                inserted["products"] += 1

            for item_name, category, quantity, unit, minimum in INVENTORY:
                exists = db.query(Inventory.id).filter(func.lower(Inventory.item_name) == item_name.lower()).first()
                if exists:
                    continue
                db.add(
                    Inventory(
                        item_name=item_name,
                        category=category,
                        quantity=quantity,
                        unit=unit,
                        min_stock_level=minimum,
                    )
                )
                inserted["inventory"] += 1

            for number, capacity, floor in TABLES:
                if db.query(Table.id).filter(Table.number == number).first():
                    continue
                db.add(Table(number=number, capacity=capacity, floor=floor, status="Available"))
                inserted["tables"] += 1

            db.flush()
            for name, product_name, value, unit, description in PROMOTIONS:
                if db.query(Discount.id).filter(Discount.name == name).first():
                    continue
                menu = db.query(Menu).filter(func.lower(Menu.name) == product_name.lower()).first()
                if menu is None:
                    raise RuntimeError(f"Promotion target product is missing: {product_name}")
                active_for_menu = (
                    db.query(Discount.id)
                    .filter(
                        Discount.menu_id == menu.id,
                        Discount.is_active.is_(True),
                        Discount.start_date <= today,
                        Discount.end_date >= today,
                    )
                    .first()
                )
                if active_for_menu:
                    continue
                db.add(
                    Discount(
                        name=name,
                        discount_type="individual",
                        menu_id=menu.id,
                        discount_value=value,
                        discount_unit=unit,
                        start_date=today,
                        end_date=today + timedelta(days=30),
                        is_active=True,
                        description=description,
                    )
                )
                inserted["promotions"] += 1

    print({"inserted": inserted, "image_files_created_or_reused": len(image_paths)})


def main():
    parser = argparse.ArgumentParser(
        description="Idempotently add a realistic catalog and stock to the existing Neon database."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Insert missing records. Without this flag, show a read-only plan.",
    )
    args = parser.parse_args()
    seed(args.apply)


if __name__ == "__main__":
    main()
