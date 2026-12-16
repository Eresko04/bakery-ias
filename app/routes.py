from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import login_user, logout_user, login_required, current_user
from werkzeug.security import check_password_hash
from sqlalchemy import or_, func, text
from app import db
from app.decorators import role_required
from datetime import datetime, timedelta, date
from decimal import Decimal, InvalidOperation
from app.models import SaleItem, ProductStock
from app.models import (
    User,
    Outlet,
    Product,
    RawMaterial,
    ProductionOrder,
    ProductionOrderItem,
    ProductionBatch,
    Recipe,
    RecipeIngredient,
    ProductStock,
    Sale,
    Supplier,
    MaterialBatch,
    MaterialMovement,
    WriteOff,
    AuditLog,
    QualityCheck
)

main = Blueprint("main", __name__)

@main.route("/login", methods=["GET", "POST"])
def login():

    if current_user.is_authenticated:
        return redirect(url_for("main.index"))

    if request.method == "POST":

        login_value = request.form.get("login", "").strip()
        password = request.form.get("password", "")

        user = User.query.filter_by(login=login_value).first()

        if user and user.is_active and check_password_hash(
            user.password_hash, password
        ):
            login_user(user)
            return redirect(url_for("main.index"))

        flash("Неверный логин или пароль.", "error")

    return render_template("login.html")

@main.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("main.login"))

@main.route("/")
@login_required
def index():

    outlet_count = Outlet.query.count()
    product_count = Product.query.count()
    material_count = RawMaterial.query.count()
    order_count = ProductionOrder.query.count()
    sale_count = Sale.query.count()

    outlets = Outlet.query.order_by(Outlet.outlet_id).all()

    return render_template(
        "index.html",
        outlet_count=outlet_count,
        product_count=product_count,
        material_count=material_count,
        order_count=order_count,
        sale_count=sale_count,
        outlets=outlets
    )
# Раздел управления торговыми точками
@main.route("/outlets")
@role_required("Администратор", "Руководитель")
def outlets_page():
    outlets = Outlet.query.order_by(Outlet.outlet_id).all()
    return render_template("outlets.html", outlets=outlets)

# Раздел складского учёта

@main.route("/warehouse")
@role_required("Администратор", "Руководитель", "Заведующий складом")
def warehouse_page():
    from decimal import Decimal
    from app.models import MaterialBatch

    materials = RawMaterial.query.order_by(
        RawMaterial.material_id
    ).all()

    warehouse_data = []

    for material in materials:
        batches = MaterialBatch.query.filter_by(
            material_id=material.material_id
        ).all()

        balance = sum(
            (batch.quantity_remaining for batch in batches),
            Decimal("0")
        )

        warehouse_data.append({
            "material": material,
            "balance": balance,
            "batch_count": len(batches),
            "is_low": balance <= material.min_stock
        })

    return render_template(
        "warehouse.html",
        warehouse_data=warehouse_data
    )

# Просмотр партий сырья
@main.route("/warehouse/batches")
@role_required("Администратор", "Руководитель", "Заведующий складом")
def warehouse_batches():

    batches = MaterialBatch.query.order_by(
        MaterialBatch.expiry_date.asc()
    ).all()

    today = datetime.now().date()

    batch_data = []

    for batch in batches:
        material = db.session.get(
            RawMaterial, batch.material_id
        )

        supplier = db.session.get(
            Supplier, batch.supplier_id
        ) if batch.supplier_id else None

        batch_data.append({
            "batch": batch,
            "material": material,
            "supplier": supplier,
            "expired": (
                batch.expiry_date is not None
                and batch.expiry_date < today
            ),
            "expires_soon": (
                batch.expiry_date is not None
                and today <= batch.expiry_date
                <= today + timedelta(days=7)
            )
        })

    return render_template(
        "warehouse_batches.html",
        batch_data=batch_data
    )

# Списание сырья со склада
@main.route("/warehouse/writeoff/<int:batch_id>", methods=["GET", "POST"])
@role_required("Администратор", "Руководитель", "Заведующий складом")
def writeoff_material(batch_id):

    batch = db.session.get(MaterialBatch, batch_id)

    if not batch:
        flash("Партия сырья не найдена.", "error")
        return redirect(url_for("main.warehouse_batches"))

    material = db.session.get(
        RawMaterial, batch.material_id
    )

    if request.method == "POST":
        try:
            quantity = Decimal(
                request.form.get("quantity", "")
            )

            reason = request.form.get(
                "reason", ""
            ).strip()

            if quantity <= 0:
                raise ValueError(
                    "Количество должно быть больше нуля."
                )

            if quantity > batch.quantity_remaining:
                raise ValueError(
                    "Недостаточно сырья в выбранной партии."
                )

            if not reason:
                raise ValueError(
                    "Укажите причину списания."
                )

            batch.quantity_remaining -= quantity

            writeoff = WriteOff(
                material_batch_id=batch.batch_id,
                product_id=None,
                outlet_id=None,
                quantity=quantity,
                reason=reason,
                write_off_date=datetime.now(),
                user_id=current_user.user_id
            )

            movement = MaterialMovement(
                batch_id=batch.batch_id,
                movement_type="writeoff",
                quantity=quantity,
                movement_date=datetime.now(),
                user_id=current_user.user_id,
                comment="Списание сырья: " + reason
            )

            db.session.add(writeoff)
            db.session.add(movement)
            db.session.commit()

            flash("Списание сырья зарегистрировано.", "success")

            return redirect(
                url_for("main.warehouse_batches")
            )

        except (ValueError, InvalidOperation, TypeError) as error:
            db.session.rollback()
            flash(str(error), "error")

    return render_template(
        "writeoff_material.html",
        batch=batch,
        material=material
    )

# Раздел производства
@main.route("/production")
@role_required("Администратор", "Руководитель", "Технолог")
def production_page():
    orders = ProductionOrder.query.order_by(
        ProductionOrder.planned_date.desc()
    ).all()
    return render_template("production.html", orders=orders)

# Создание производственного заказа
@main.route("/production/create", methods=["GET", "POST"])
@role_required("Администратор", "Руководитель", "Технолог")
def create_production_order():

    outlets = Outlet.query.order_by(Outlet.name).all()

    products = Product.query.filter_by(
        is_active=True
    ).order_by(Product.name).all()

    if request.method == "POST":
        try:
            outlet_id = int(request.form.get("outlet_id"))

            planned_date = datetime.strptime(
                request.form.get("planned_date"),
                "%Y-%m-%d"
            ).date()

            outlet = db.session.get(Outlet, outlet_id)

            if not outlet:
                raise ValueError("Торговая точка не найдена.")

            product_ids = request.form.getlist("product_id[]")
            quantities = request.form.getlist("quantity[]")

            if not product_ids:
                raise ValueError("Добавьте продукцию в заказ.")

            order_items = []
            requirements = {}

            for product_id_value, quantity_value in zip(
                product_ids, quantities
            ):
                product_id = int(product_id_value)
                quantity = Decimal(quantity_value)

                product = db.session.get(Product, product_id)

                if not product or not product.is_active:
                    raise ValueError("Выбрана недоступная продукция.")

                if quantity <= 0:
                    raise ValueError("Количество должно быть больше нуля.")

                recipe = Recipe.query.filter_by(
                    product_id=product_id,
                    is_active=True
                ).order_by(
                    Recipe.version.desc()
                ).first()

                if not recipe:
                    raise ValueError(
                        f"Для продукции «{product.name}» нет активной рецептуры."
                    )

                ingredients = RecipeIngredient.query.filter_by(
                    recipe_id=recipe.recipe_id
                ).all()

                if not ingredients:
                    raise ValueError(
                        f"Рецептура продукции «{product.name}» не содержит ингредиентов."
                    )

                order_items.append({
                    "product_id": product_id,
                    "quantity": quantity
                })

                for ingredient in ingredients:
                    required = (
                        ingredient.quantity
                        * quantity
                        / recipe.output_quantity
                    )

                    material_id = ingredient.material_id

                    requirements[material_id] = (
                        requirements.get(material_id, Decimal("0"))
                        + required
                    )

            # Проверяем наличие сырья на складе
            for material_id, required in requirements.items():

                batches = MaterialBatch.query.filter_by(
                    material_id=material_id
                ).all()

                available = sum(
                    (b.quantity_remaining for b in batches),
                    Decimal("0")
                )

                material = db.session.get(
                    RawMaterial, material_id
                )

                if available < required:
                    raise ValueError(
                        f"Недостаточно сырья «{material.name}». "
                        f"Требуется: {required}, доступно: {available}."
                    )

            order = ProductionOrder(
                outlet_id=outlet_id,
                planned_date=planned_date,
                status="Запланирован",
                created_by=current_user.user_id
            )

            db.session.add(order)
            db.session.flush()

            for item in order_items:
                order_item = ProductionOrderItem(
                    order_id=order.order_id,
                    product_id=item["product_id"],
                    planned_quantity=item["quantity"],
                    actual_quantity=Decimal("0")
                )

                db.session.add(order_item)

            db.session.commit()

            flash(
                f"Производственный заказ №{order.order_id} создан.",
                "success"
            )

            return redirect(url_for("main.production_page"))

        except (ValueError, InvalidOperation, TypeError) as error:
            db.session.rollback()
            flash(str(error), "error")

    return render_template(
        "create_production_order.html",
        outlets=outlets,
        products=products
    )

# Раздел продаж
@main.route("/sales")
@role_required("Администратор", "Руководитель", "Продавец")
def sales_page():
    # Продавец видит продажи только своей торговой точки.
    if current_user.role.role_name == "Продавец":
        if not current_user.outlet_id:
            flash("Для вашей учётной записи не назначена торговая точка.", "error")
            return render_template(
                "sales.html",
                sales_data=[],
                outlets=[],
                can_create=False
            )

        sales = Sale.query.filter_by(
            outlet_id=current_user.outlet_id
        ).order_by(Sale.sale_date.desc()).all()

        outlets = Outlet.query.filter_by(
            outlet_id=current_user.outlet_id
        ).all()
    else:
        sales = Sale.query.order_by(Sale.sale_date.desc()).all()
        outlets = Outlet.query.order_by(Outlet.name).all()

    sales_data = []

    for sale in sales:
        outlet = db.session.get(Outlet, sale.outlet_id)
        user = db.session.get(User, sale.user_id) if sale.user_id else None

        sales_data.append({
            "sale": sale,
            "outlet": outlet,
            "user": user
        })

    return render_template(
        "sales.html",
        sales_data=sales_data,
        outlets=outlets,
        can_create=bool(outlets)
    )


@main.route("/sales/create", methods=["GET", "POST"])
@role_required("Администратор", "Руководитель", "Продавец")
def create_sale():
    products = Product.query.filter_by(
        is_active=True
    ).order_by(Product.name).all()

    is_seller = current_user.role.role_name == "Продавец"

    if is_seller:
        if not current_user.outlet_id:
            flash("Для вашей учётной записи не назначена торговая точка.", "error")
            return redirect(url_for("main.sales_page"))

        outlets = Outlet.query.filter_by(
            outlet_id=current_user.outlet_id
        ).all()
    else:
        outlets = Outlet.query.order_by(Outlet.name).all()

    if request.method == "POST":
        try:
            # Определяем торговую точку.
            if is_seller:
                outlet_id = current_user.outlet_id
            else:
                outlet_id = int(request.form.get("outlet_id", ""))

            outlet = db.session.get(Outlet, outlet_id)

            if not outlet:
                raise ValueError("Выбранная торговая точка не найдена.")

            # Получаем товары и количества из формы.
            product_ids = request.form.getlist("product_id[]")
            quantities = request.form.getlist("quantity[]")

            if len(product_ids) != len(quantities):
                raise ValueError("Некорректные данные о товарах.")

            # Объединяем повторяющиеся позиции.
            sale_positions = {}

            for product_value, quantity_value in zip(product_ids, quantities):
                if not product_value and not quantity_value:
                    continue

                if not product_value or not quantity_value:
                    raise ValueError("Для каждой позиции необходимо выбрать товар и указать количество.")

                product_id = int(product_value)
                quantity = Decimal(quantity_value.replace(",", "."))

                if quantity <= 0:
                    raise ValueError("Количество товара должно быть больше нуля.")

                sale_positions[product_id] = (
                    sale_positions.get(product_id, Decimal("0")) + quantity
                )

            if not sale_positions:
                raise ValueError("Добавьте хотя бы один товар в продажу.")

            # Проверяем товары и наличие остатков.
            sale_lines = []
            total_amount = Decimal("0")

            for product_id, quantity in sale_positions.items():
                product = db.session.get(Product, product_id)

                if not product or not product.is_active:
                    raise ValueError("Один из выбранных товаров не найден или неактивен.")

                stock = ProductStock.query.filter_by(
                    outlet_id=outlet_id,
                    product_id=product_id
                ).with_for_update().first()

                if not stock or stock.quantity < quantity:
                    available = stock.quantity if stock else Decimal("0")
                    raise ValueError(
                        f"Недостаточно товара «{product.name}». "
                        f"Доступно: {available} {product.unit}."
                    )

                price = Decimal(product.sale_price)
                amount = quantity * price

                sale_lines.append({
                    "product": product,
                    "stock": stock,
                    "quantity": quantity,
                    "price": price,
                    "amount": amount
                })

                total_amount += amount

            # Создаём основную запись продажи.
            sale = Sale(
                outlet_id=outlet_id,
                user_id=current_user.user_id,
                sale_date=datetime.now(),
                total_amount=total_amount
            )

            db.session.add(sale)
            db.session.flush()

            # Сохраняем состав продажи и уменьшаем остатки.
            for line in sale_lines:
                db.session.add(SaleItem(
                    sale_id=sale.sale_id,
                    product_id=line["product"].product_id,
                    quantity=line["quantity"],
                    price=line["price"],
                    amount=line["amount"]
                ))

                line["stock"].quantity -= line["quantity"]
                line["stock"].updated_at = datetime.now()

            # Записываем действие в журнал аудита.
            db.session.add(AuditLog(
                user_id=current_user.user_id,
                action="Регистрация продажи",
                entity_name="sales",
                entity_id=sale.sale_id,
                action_date=datetime.now(),
                details=f"Торговая точка: {outlet.name}. Сумма: {total_amount}."
            ))

            db.session.commit()

            flash(
                f"Продажа № {sale.sale_id} успешно оформлена. "
                f"Сумма: {total_amount:.2f} руб.",
                "success"
            )

            return redirect(url_for("main.sales_page"))

        except (ValueError, InvalidOperation, TypeError) as error:
            db.session.rollback()
            flash(str(error), "error")

        except Exception:
            db.session.rollback()
            raise

    return render_template(
        "create_sale.html",
        products=products,
        outlets=outlets,
        is_seller=is_seller
    )

# Раздел контроля качества
# Раздел контроля качества
@main.route("/quality")
@role_required("Администратор", "Руководитель", "Контролер качества")
def quality_page():

    checks = QualityCheck.query.order_by(
        QualityCheck.check_date.desc()
    ).all()

    pending_batches = ProductionBatch.query.filter_by(
        quality_status="Ожидает проверки"
    ).order_by(
        ProductionBatch.production_date.asc()
    ).all()

    pending_data = []

    for batch in pending_batches:
        item = db.session.get(
            ProductionOrderItem,
            batch.item_id
        )

        order = db.session.get(
            ProductionOrder,
            item.order_id
        )

        product = db.session.get(
            Product,
            item.product_id
        )

        outlet = db.session.get(
            Outlet,
            order.outlet_id
        )

        pending_data.append({
            "batch": batch,
            "item": item,
            "order": order,
            "product": product,
            "outlet": outlet
        })

    return render_template(
        "quality.html",
        checks=checks,
        pending_data=pending_data
    )


@main.route("/warehouse/receive", methods=["GET", "POST"])
@role_required("Администратор", "Руководитель", "Заведующий складом")
def receive_material():
    materials = RawMaterial.query.order_by(RawMaterial.name).all()
    suppliers = Supplier.query.order_by(Supplier.name).all()

    if request.method == "POST":
        try:
            material_id = int(request.form.get("material_id"))
            supplier_id = int(request.form.get("supplier_id"))
            batch_number = request.form.get("batch_number", "").strip()
            received_date = datetime.strptime(
                request.form.get("received_date"), "%Y-%m-%d"
            ).date()

            expiry_value = request.form.get("expiry_date")
            expiry_date = (
                datetime.strptime(expiry_value, "%Y-%m-%d").date()
                if expiry_value else None
            )

            quantity = Decimal(request.form.get("quantity", ""))

            material = db.session.get(RawMaterial, material_id)
            supplier = db.session.get(Supplier, supplier_id)

            if not material or not supplier:
                raise ValueError("Выбранное сырьё или поставщик не найден.")

            if not batch_number or quantity <= 0:
                raise ValueError("Укажите номер партии и положительное количество.")

            if expiry_date and expiry_date < received_date:
                raise ValueError("Срок годности не может быть раньше даты поступления.")

            batch = MaterialBatch(
                material_id=material_id,
                supplier_id=supplier_id,
                batch_number=batch_number,
                received_date=received_date,
                expiry_date=expiry_date,
                quantity_received=quantity,
                quantity_remaining=quantity
            )

            db.session.add(batch)
            db.session.flush()

            movement = MaterialMovement(
                batch_id=batch.batch_id,
                movement_type="receipt",
                quantity=quantity,
                movement_date=datetime.now(),
                user_id=current_user.user_id,
                comment="Поступление сырья от поставщика"
            )

            db.session.add(movement)
            db.session.commit()

            flash("Поступление сырья успешно зарегистрировано.", "success")
            return redirect(url_for("main.warehouse_page"))

        except (ValueError, InvalidOperation, TypeError) as error:
            db.session.rollback()
            flash(str(error), "error")

    return render_template(
        "receive_material.html",
        materials=materials,
        suppliers=suppliers
    )

# Запуск производственного заказа
@main.route("/production/<int:order_id>/start", methods=["POST"])
@role_required("Администратор", "Руководитель", "Технолог")
def start_production(order_id):

    order = db.session.get(ProductionOrder, order_id)

    if not order:
        flash("Производственный заказ не найден.", "error")
        return redirect(url_for("main.production_page"))

    if order.status != "Запланирован":
        flash("Этот заказ уже запускался или завершён.", "error")
        return redirect(url_for("main.production_page"))

    try:
        today = datetime.now().date()

        items = ProductionOrderItem.query.filter_by(
            order_id=order.order_id
        ).all()

        if not items:
            raise ValueError("В заказе отсутствуют изделия.")

        requirements = {}
        item_recipes = {}

        # Рассчитываем потребность в сырье по рецептурам
        for item in items:

            quantity = Decimal(item.planned_quantity)

            if quantity <= 0:
                raise ValueError("Количество продукции должно быть больше нуля.")

            recipe = Recipe.query.filter_by(
                product_id=item.product_id,
                is_active=True
            ).order_by(
                Recipe.version.desc()
            ).first()

            if not recipe:
                product = db.session.get(Product, item.product_id)
                raise ValueError(
                    f"Для изделия «{product.name}» нет активной рецептуры."
                )

            ingredients = RecipeIngredient.query.filter_by(
                recipe_id=recipe.recipe_id
            ).all()

            if not ingredients:
                raise ValueError("Рецептура не содержит ингредиентов.")

            item_recipes[item.item_id] = (
                recipe,
                ingredients
            )

            for ingredient in ingredients:
                required = (
                    Decimal(ingredient.quantity)
                    * quantity
                    / Decimal(recipe.output_quantity)
                )

                material_id = ingredient.material_id

                requirements[material_id] = (
                    requirements.get(material_id, Decimal("0"))
                    + required
                )

        # Получаем доступные партии и проверяем остатки
        available_batches = {}

        for material_id, required in requirements.items():

            batches = MaterialBatch.query.filter(
                MaterialBatch.material_id == material_id,
                MaterialBatch.quantity_remaining > 0,
                or_(
                    MaterialBatch.expiry_date.is_(None),
                    MaterialBatch.expiry_date >= today
                )
            ).order_by(
                MaterialBatch.expiry_date.asc().nullslast(),
                MaterialBatch.received_date.asc(),
                MaterialBatch.batch_id.asc()
            ).with_for_update().all()

            available = sum(
                (Decimal(batch.quantity_remaining) for batch in batches),
                Decimal("0")
            )

            material = db.session.get(RawMaterial, material_id)

            if available < required:
                raise ValueError(
                    f"Недостаточно сырья «{material.name}». "
                    f"Требуется: {required}, доступно: {available}."
                )

            available_batches[material_id] = batches

        # Списываем сырьё по партиям и создаём производственные партии
        for item in items:

            recipe, ingredients = item_recipes[item.item_id]
            quantity = Decimal(item.planned_quantity)

            for ingredient in ingredients:

                material_id = ingredient.material_id

                required = (
                    Decimal(ingredient.quantity)
                    * quantity
                    / Decimal(recipe.output_quantity)
                )

                remaining = required

                for batch in available_batches[material_id]:

                    if remaining <= 0:
                        break

                    batch_balance = Decimal(batch.quantity_remaining)

                    if batch_balance <= 0:
                        continue

                    deducted = min(batch_balance, remaining)

                    batch.quantity_remaining -= deducted
                    remaining -= deducted

                    movement = MaterialMovement(
                        batch_id=batch.batch_id,
                        movement_type="production",
                        quantity=deducted,
                        movement_date=datetime.now(),
                        user_id=current_user.user_id,
                        comment=f"Списание на производство по заказу №{order.order_id}"
                    )

                    db.session.add(movement)

                if remaining > 0:
                    raise ValueError(
                        "Не удалось полностью списать сырьё. "
                        "Операция отменена."
                    )

            item.actual_quantity = quantity

            production_batch = ProductionBatch(
                item_id=item.item_id,
                batch_number=(
                    f"PB-{order.order_id}-{item.item_id}-"
                    f"{datetime.now().strftime('%Y%m%d%H%M%S%f')}"
                ),
                production_date=datetime.now(),
                quantity=quantity,
                quality_status="Ожидает проверки"
            )

            db.session.add(production_batch)

        order.status = "Ожидает контроля качества"

        db.session.add(AuditLog(
            user_id=current_user.user_id,
            action="Запуск производства",
            entity_name="production_orders",
            entity_id=order.order_id,
            action_date=datetime.now(),
            details=f"Запущен производственный заказ №{order.order_id}"
        ))

        db.session.commit()

        flash(
            f"Заказ №{order.order_id} запущен. "
            "Сырьё списано, партии направлены на контроль качества.",
            "success"
        )

    except (ValueError, InvalidOperation, TypeError) as error:
        db.session.rollback()
        flash(str(error), "error")

    except Exception:
        db.session.rollback()
        raise

    return redirect(url_for("main.production_page"))

# Регистрация результата контроля качества
@main.route("/quality/check/<int:batch_id>", methods=["POST"])
@role_required("Администратор", "Руководитель", "Контролер качества")
def check_production_batch(batch_id):

    batch = db.session.get(ProductionBatch, batch_id)

    if not batch:
        flash("Производственная партия не найдена.", "error")
        return redirect(url_for("main.quality_page"))

    if batch.quality_status != "Ожидает проверки":
        flash("Эта партия уже прошла контроль качества.", "error")
        return redirect(url_for("main.quality_page"))

    try:
        result = request.form.get("result", "").strip()
        comments = request.form.get("comments", "").strip()

        if result not in ("Годен", "Брак"):
            raise ValueError("Выберите результат проверки.")

        item = db.session.get(
            ProductionOrderItem,
            batch.item_id
        )

        order = db.session.get(
            ProductionOrder,
            item.order_id
        )

        product = db.session.get(
            Product,
            item.product_id
        )

        batch.quality_status = result

        quality_check = QualityCheck(
            production_batch_id=batch.production_batch_id,
            user_id=current_user.user_id,
            check_date=datetime.now(),
            result=result,
            comments=comments
        )

        db.session.add(quality_check)

        if result == "Годен":

            # Зачисляем годную продукцию на склад торговой точки
            stock = ProductStock.query.filter_by(
                outlet_id=order.outlet_id,
                product_id=item.product_id
            ).first()

            if stock:
                stock.quantity += batch.quantity
                stock.updated_at = datetime.now()
            else:
                stock = ProductStock(
                    outlet_id=order.outlet_id,
                    product_id=item.product_id,
                    quantity=batch.quantity,
                    updated_at=datetime.now()
                )
                db.session.add(stock)

            message = (
                f"Партия {batch.batch_number} прошла контроль. "
                "Продукция зачислена на склад."
            )

        else:

            # Брак фиксируется как списание готовой продукции
            writeoff = WriteOff(
                material_batch_id=None,
                product_id=item.product_id,
                outlet_id=order.outlet_id,
                quantity=batch.quantity,
                reason=(
                    "Брак по результатам контроля качества. "
                    + (comments or "Причина не указана.")
                ),
                write_off_date=datetime.now(),
                user_id=current_user.user_id
            )

            db.session.add(writeoff)

            message = (
                f"Партия {batch.batch_number} признана браком. "
                "Зарегистрировано списание продукции."
            )

        db.session.add(AuditLog(
            user_id=current_user.user_id,
            action="Контроль качества",
            entity_name="production_batches",
            entity_id=batch.production_batch_id,
            action_date=datetime.now(),
            details=(
                f"Партия {batch.batch_number}: {result}. "
                f"Изделие: {product.name}. {comments}"
            )
        ))

        db.session.flush()

        # Проверяем, завершена ли проверка всех партий заказа
        remaining_batches = ProductionBatch.query.join(
            ProductionOrderItem,
            ProductionBatch.item_id == ProductionOrderItem.item_id
        ).filter(
            ProductionOrderItem.order_id == order.order_id,
            ProductionBatch.quality_status == "Ожидает проверки"
        ).count()

        if remaining_batches == 0:
            order.status = "Завершён"

        db.session.commit()

        flash(message, "success")

    except (ValueError, InvalidOperation, TypeError) as error:
        db.session.rollback()
        flash(str(error), "error")

    except Exception:
        db.session.rollback()
        raise

    return redirect(url_for("main.quality_page"))


# Аналитический модуль
@main.route("/analytics")
@role_required("Администратор", "Руководитель")
def analytics_page():

    # Период по умолчанию — последние 30 дней.
    today = date.today()
    default_start = today - timedelta(days=29)

    start_value = request.args.get(
        "start_date",
        default_start.isoformat()
    )

    end_value = request.args.get(
        "end_date",
        today.isoformat()
    )

    outlet_value = request.args.get("outlet_id", "")

    try:
        start_date = datetime.strptime(
            start_value, "%Y-%m-%d"
        ).date()

        end_date = datetime.strptime(
            end_value, "%Y-%m-%d"
        ).date()

        if start_date > end_date:
            raise ValueError("Начальная дата не может быть позже конечной.")

        outlet_id = int(outlet_value) if outlet_value else None

        if outlet_id is not None and not db.session.get(Outlet, outlet_id):
            raise ValueError("Выбранная торговая точка не найдена.")

    except (ValueError, TypeError):
        flash("Некорректный период или торговая точка. Установлен период по умолчанию.", "error")
        start_date = default_start
        end_date = today
        outlet_id = None

    start_datetime = datetime.combine(
        start_date,
        datetime.min.time()
    )

    end_datetime = datetime.combine(
        end_date + timedelta(days=1),
        datetime.min.time()
    )

    # Общие условия для всех аналитических запросов.
    filters = [
        Sale.sale_date >= start_datetime,
        Sale.sale_date < end_datetime
    ]

    if outlet_id:
        filters.append(Sale.outlet_id == outlet_id)

    # 1. Общие показатели выручки.
    summary = db.session.query(
        func.count(Sale.sale_id),
        func.coalesce(func.sum(Sale.total_amount), 0),
        func.coalesce(func.avg(Sale.total_amount), 0)
    ).filter(*filters).one()

    sale_count = summary[0]
    total_revenue = summary[1]
    average_check = summary[2]

    # 2. Продажи по торговым точкам.
    outlet_rows = db.session.query(
        Outlet.name,
        func.count(Sale.sale_id),
        func.coalesce(func.sum(Sale.total_amount), 0)
    ).join(
        Sale,
        Sale.outlet_id == Outlet.outlet_id
    ).filter(
        *filters
    ).group_by(
        Outlet.outlet_id,
        Outlet.name
    ).order_by(
        func.sum(Sale.total_amount).desc()
    ).all()

    outlet_stats = [
        {
            "name": row[0],
            "sale_count": row[1],
            "revenue": float(row[2])
        }
        for row in outlet_rows
    ]

    # 3. Популярность продукции.
    product_rows = db.session.query(
        Product.name,
        func.coalesce(func.sum(SaleItem.quantity), 0),
        func.coalesce(func.sum(SaleItem.amount), 0)
    ).join(
        SaleItem,
        SaleItem.product_id == Product.product_id
    ).join(
        Sale,
        Sale.sale_id == SaleItem.sale_id
    ).filter(
        *filters
    ).group_by(
        Product.product_id,
        Product.name
    ).order_by(
        func.sum(SaleItem.quantity).desc()
    ).all()

    product_stats = [
        {
            "name": row[0],
            "quantity": float(row[1]),
            "revenue": float(row[2])
        }
        for row in product_rows
    ]

    # 4. Динамика выручки по дням.
    daily_revenue_rows = db.session.query(
        func.date(Sale.sale_date),
        func.coalesce(func.sum(Sale.total_amount), 0)
    ).filter(
        *filters
    ).group_by(
        func.date(Sale.sale_date)
    ).order_by(
        func.date(Sale.sale_date)
    ).all()

    # Отдельный запрос количества проданной продукции.
    daily_quantity_rows = db.session.query(
        func.date(Sale.sale_date),
        func.coalesce(func.sum(SaleItem.quantity), 0)
    ).join(
        SaleItem,
        SaleItem.sale_id == Sale.sale_id
    ).filter(
        *filters
    ).group_by(
        func.date(Sale.sale_date)
    ).all()

    revenue_by_day = {
        row[0]: float(row[1])
        for row in daily_revenue_rows
    }

    quantity_by_day = {
        row[0]: float(row[1])
        for row in daily_quantity_rows
    }

    daily_labels = []
    daily_revenue = []
    daily_quantity = []

    current_date = start_date

    while current_date <= end_date:
        daily_labels.append(current_date.strftime("%d.%m.%Y"))

        daily_revenue.append(
            revenue_by_day.get(current_date, 0)
        )

        daily_quantity.append(
            quantity_by_day.get(current_date, 0)
        )

        current_date += timedelta(days=1)

    outlets = Outlet.query.order_by(Outlet.name).all()

    return render_template(
        "analytics.html",
        start_date=start_date.isoformat(),
        end_date=end_date.isoformat(),
        selected_outlet=outlet_id,
        outlets=outlets,
        sale_count=sale_count,
        total_revenue=total_revenue,
        average_check=average_check,
        outlet_stats=outlet_stats,
        product_stats=product_stats,
        daily_labels=daily_labels,
        daily_revenue=daily_revenue,
        daily_quantity=daily_quantity
    )


# Журнал действий пользователей
@main.route("/audit-log")
@role_required("Администратор", "Руководитель")
def audit_log_page():

    start_value = request.args.get("start_date", "")
    end_value = request.args.get("end_date", "")
    user_value = request.args.get("user_id", "")
    action_value = request.args.get("action", "")

    query = db.session.query(
        AuditLog,
        User.full_name
    ).outerjoin(
        User,
        AuditLog.user_id == User.user_id
    )

    # Фильтр по начальной дате.
    if start_value:
        try:
            start_date = datetime.strptime(
                start_value, "%Y-%m-%d"
            ).date()

            query = query.filter(
                AuditLog.action_date >= datetime.combine(
                    start_date,
                    datetime.min.time()
                )
            )
        except ValueError:
            flash("Некорректная начальная дата.", "error")
            start_value = ""

    # Фильтр по конечной дате.
    if end_value:
        try:
            end_date = datetime.strptime(
                end_value, "%Y-%m-%d"
            ).date()

            query = query.filter(
                AuditLog.action_date < datetime.combine(
                    end_date + timedelta(days=1),
                    datetime.min.time()
                )
            )
        except ValueError:
            flash("Некорректная конечная дата.", "error")
            end_value = ""

    # Фильтр по пользователю.
    if user_value:
        try:
            selected_user_id = int(user_value)
            query = query.filter(
                AuditLog.user_id == selected_user_id
            )
        except ValueError:
            flash("Некорректный пользователь.", "error")
            user_value = ""

    # Поиск по типу действия.
    if action_value:
        query = query.filter(
            AuditLog.action.ilike(f"%{action_value}%")
        )

    log_rows = query.order_by(
        AuditLog.action_date.desc()
    ).limit(500).all()

    logs = []

    for log, user_name in log_rows:
        logs.append({
            "log_id": log.log_id,
            "user_name": user_name or "Пользователь не указан",
            "action": log.action,
            "entity_name": log.entity_name,
            "entity_id": log.entity_id,
            "action_date": log.action_date,
            "details": log.details
        })

    users = User.query.order_by(User.full_name).all()

    return render_template(
        "audit_log.html",
        logs=logs,
        users=users,
        start_date=start_value,
        end_date=end_value,
        selected_user=user_value,
        selected_action=action_value
    )


# Мониторинг аналитического хранилища и ETL
@main.route("/analytics/monitoring")
@role_required("Администратор", "Руководитель")
def analytics_monitoring_page():
    latest_run = None
    recent_runs = []
    quality_checks = []
    row_counts = {}
    quality_summary = {"passed": 0, "failed": 0}
    page_error = None

    try:
        latest_row = db.session.execute(text("""
            SELECT run_id, started_at, finished_at, status, rows_loaded,
                   error_message,
                   CASE
                     WHEN finished_at IS NOT NULL
                     THEN ROUND(EXTRACT(EPOCH FROM (finished_at - started_at))::numeric, 2)
                     ELSE NULL
                   END AS duration_seconds
            FROM analytics.etl_runs
            ORDER BY started_at DESC
            LIMIT 1
        """)).mappings().first()

        if latest_row:
            latest_run = dict(latest_row)
            loaded = latest_run.get("rows_loaded") or {}
            latest_run["loaded_items"] = [
                {"name": name, "count": value}
                for name, value in loaded.items()
            ]
            latest_run["total_rows"] = sum(
                int(value or 0) for value in loaded.values()
            )

        recent_rows = db.session.execute(text("""
            SELECT run_id, started_at, finished_at, status,
                   CASE
                     WHEN finished_at IS NOT NULL
                     THEN ROUND(EXTRACT(EPOCH FROM (finished_at - started_at))::numeric, 2)
                     ELSE NULL
                   END AS duration_seconds,
                   error_message
            FROM analytics.etl_runs
            ORDER BY started_at DESC
            LIMIT 10
        """)).mappings().all()
        recent_runs = [dict(row) for row in recent_rows]

        if latest_run:
            check_rows = db.session.execute(text("""
                SELECT check_name, status, checked_at, details
                FROM analytics.dq_results
                WHERE run_id = :run_id
                ORDER BY checked_at, dq_id
            """), {"run_id": latest_run["run_id"]}).mappings().all()
            quality_checks = [dict(row) for row in check_rows]

        quality_counts = db.session.execute(text("""
            SELECT
                COUNT(*) FILTER (WHERE status = 'passed') AS passed,
                COUNT(*) FILTER (WHERE status = 'failed') AS failed
            FROM analytics.dq_results
            WHERE run_id = (
                SELECT run_id FROM analytics.etl_runs
                ORDER BY started_at DESC LIMIT 1
            )
        """)).mappings().first()
        if quality_counts:
            quality_summary = {
                "passed": int(quality_counts["passed"] or 0),
                "failed": int(quality_counts["failed"] or 0)
            }

        count_rows = db.session.execute(text("""
            SELECT 'Продажи' AS title, COUNT(*) AS amount FROM analytics.fact_sales
            UNION ALL
            SELECT 'Производство', COUNT(*) FROM analytics.fact_production
            UNION ALL
            SELECT 'Контроль качества', COUNT(*) FROM analytics.fact_quality
            UNION ALL
            SELECT 'Движение сырья', COUNT(*) FROM analytics.fact_material_movement
            UNION ALL
            SELECT 'Списания', COUNT(*) FROM analytics.fact_writeoff
        """)).mappings().all()
        row_counts = {row["title"]: int(row["amount"]) for row in count_rows}

    except Exception as exc:
        db.session.rollback()
        page_error = str(exc)

    return render_template(
        "analytics_monitoring.html",
        latest_run=latest_run,
        recent_runs=recent_runs,
        quality_checks=quality_checks,
        quality_summary=quality_summary,
        row_counts=row_counts,
        page_error=page_error
    )
