from app import db
from flask_login import UserMixin

class Outlet(db.Model):
    __tablename__ = "outlets"

    outlet_id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String, nullable=False)
    address = db.Column(db.String)
    phone = db.Column(db.String)
    status = db.Column(db.String, nullable=False)

class Role(db.Model):
    __tablename__ = "roles"

    role_id = db.Column(db.Integer, primary_key=True)
    role_name = db.Column(db.String, nullable=False)
    description = db.Column(db.Text)

class User(UserMixin, db.Model):
    __tablename__ = "users"

    user_id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String, nullable=False)
    login = db.Column(db.String, nullable=False)
    password_hash = db.Column(db.String, nullable=False)

    role_id = db.Column(
        db.Integer,
        db.ForeignKey("roles.role_id"),
        nullable=False
    )

    outlet_id = db.Column(
        db.Integer,
        db.ForeignKey("outlets.outlet_id")
    )

    is_active = db.Column(db.Boolean, nullable=False)

    def get_id(self):
        return str(self.user_id)

    role = db.relationship("Role", foreign_keys=[role_id])
    outlet = db.relationship("Outlet", foreign_keys=[outlet_id])

class Supplier(db.Model):
    __tablename__ = "suppliers"

    supplier_id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String, nullable=False)
    contact_person = db.Column(db.String)
    phone = db.Column(db.String)
    email = db.Column(db.String)
    address = db.Column(db.String)

class RawMaterial(db.Model):
    __tablename__ = "raw_materials"

    material_id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String, nullable=False)
    unit = db.Column(db.String, nullable=False)
    description = db.Column(db.Text)
    min_stock = db.Column(db.Numeric, nullable=False)

class Product(db.Model):
    __tablename__ = "products"

    product_id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String, nullable=False)
    category = db.Column(db.String)
    unit = db.Column(db.String, nullable=False)
    sale_price = db.Column(db.Numeric, nullable=False)
    is_active = db.Column(db.Boolean, nullable=False)

class Recipe(db.Model):
    __tablename__ = "recipes"

    recipe_id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey("products.product_id"), nullable=False)
    version = db.Column(db.Integer, nullable=False)
    output_quantity = db.Column(db.Numeric, nullable=False)
    description = db.Column(db.Text)
    is_active = db.Column(db.Boolean, nullable=False)

class RecipeIngredient(db.Model):
    __tablename__ = "recipe_ingredients"

    ingredient_id = db.Column(db.Integer, primary_key=True)
    recipe_id = db.Column(db.Integer, db.ForeignKey("recipes.recipe_id"), nullable=False)
    material_id = db.Column(db.Integer, db.ForeignKey("raw_materials.material_id"), nullable=False)
    quantity = db.Column(db.Numeric, nullable=False)

class MaterialBatch(db.Model):
    __tablename__ = "material_batches"

    batch_id = db.Column(db.Integer, primary_key=True)
    material_id = db.Column(db.Integer, db.ForeignKey("raw_materials.material_id"), nullable=False)
    supplier_id = db.Column(db.Integer, db.ForeignKey("suppliers.supplier_id"))
    batch_number = db.Column(db.String, nullable=False)
    received_date = db.Column(db.Date, nullable=False)
    expiry_date = db.Column(db.Date)
    quantity_received = db.Column(db.Numeric, nullable=False)
    quantity_remaining = db.Column(db.Numeric, nullable=False)

class MaterialMovement(db.Model):
    __tablename__ = "material_movements"

    movement_id = db.Column(db.Integer, primary_key=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("material_batches.batch_id"), nullable=False)
    movement_type = db.Column(db.String, nullable=False)
    quantity = db.Column(db.Numeric, nullable=False)
    movement_date = db.Column(db.DateTime, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.user_id"))
    comment = db.Column(db.Text)

class ProductionOrder(db.Model):
    __tablename__ = "production_orders"

    order_id = db.Column(db.Integer, primary_key=True)
    outlet_id = db.Column(db.Integer, db.ForeignKey("outlets.outlet_id"), nullable=False)
    planned_date = db.Column(db.Date, nullable=False)
    status = db.Column(db.String, nullable=False)
    created_by = db.Column(db.Integer, db.ForeignKey("users.user_id"))

class ProductionOrderItem(db.Model):
    __tablename__ = "production_order_items"

    item_id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("production_orders.order_id"), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey("products.product_id"), nullable=False)
    planned_quantity = db.Column(db.Numeric, nullable=False)
    actual_quantity = db.Column(db.Numeric, nullable=False)

class ProductionBatch(db.Model):
    __tablename__ = "production_batches"

    production_batch_id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey("production_order_items.item_id"), nullable=False)
    batch_number = db.Column(db.String, nullable=False)
    production_date = db.Column(db.DateTime, nullable=False)
    quantity = db.Column(db.Numeric, nullable=False)
    quality_status = db.Column(db.String, nullable=False)

class QualityCheck(db.Model):
    __tablename__ = "quality_checks"

    check_id = db.Column(db.Integer, primary_key=True)
    production_batch_id = db.Column(
        db.Integer,
        db.ForeignKey("production_batches.production_batch_id"),
        nullable=False
    )
    user_id = db.Column(db.Integer, db.ForeignKey("users.user_id"))
    check_date = db.Column(db.DateTime, nullable=False)
    result = db.Column(db.String, nullable=False)
    comments = db.Column(db.Text)

class ProductStock(db.Model):
    __tablename__ = "product_stock"

    stock_id = db.Column(db.Integer, primary_key=True)
    outlet_id = db.Column(db.Integer, db.ForeignKey("outlets.outlet_id"), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey("products.product_id"), nullable=False)
    quantity = db.Column(db.Numeric, nullable=False)
    updated_at = db.Column(db.DateTime, nullable=False)

class Sale(db.Model):
    __tablename__ = "sales"

    sale_id = db.Column(db.Integer, primary_key=True)
    outlet_id = db.Column(db.Integer, db.ForeignKey("outlets.outlet_id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.user_id"))
    sale_date = db.Column(db.DateTime, nullable=False)
    total_amount = db.Column(db.Numeric, nullable=False)

class SaleItem(db.Model):
    __tablename__ = "sale_items"

    sale_item_id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey("sales.sale_id"), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey("products.product_id"), nullable=False)
    quantity = db.Column(db.Numeric, nullable=False)
    price = db.Column(db.Numeric, nullable=False)
    amount = db.Column(db.Numeric, nullable=False)

class WriteOff(db.Model):
    __tablename__ = "write_offs"

    write_off_id = db.Column(db.Integer, primary_key=True)
    material_batch_id = db.Column(db.Integer, db.ForeignKey("material_batches.batch_id"))
    product_id = db.Column(db.Integer, db.ForeignKey("products.product_id"))
    outlet_id = db.Column(db.Integer, db.ForeignKey("outlets.outlet_id"))
    quantity = db.Column(db.Numeric, nullable=False)
    reason = db.Column(db.Text, nullable=False)
    write_off_date = db.Column(db.DateTime, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.user_id"))

class AuditLog(db.Model):
    __tablename__ = "audit_log"

    log_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.user_id"))
    action = db.Column(db.String, nullable=False)
    entity_name = db.Column(db.String)
    entity_id = db.Column(db.Integer)
    action_date = db.Column(db.DateTime, nullable=False)
    details = db.Column(db.Text)