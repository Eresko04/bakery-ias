from getpass import getpass

from werkzeug.security import generate_password_hash

from app import create_app, db
from app.models import User, Role

app = create_app()

with app.app_context():

    # Проверяем, существует ли администратор
    admin_role = Role.query.filter_by(
        role_name="Администратор"
    ).first()

    if admin_role is None:
        print("Ошибка: роль администратора не найдена.")
    else:
        existing_admin = User.query.filter_by(
            login="admin"
        ).first()

        if existing_admin:
            print("Пользователь admin уже существует.")
        else:
            print("Создание администратора ИАС")

            full_name = input("Введите ФИО администратора: ")
            password = getpass("Придумайте пароль: ")
            password_repeat = getpass("Повторите пароль: ")

            if not full_name.strip():
                print("ФИО не может быть пустым.")

            elif len(password) < 8:
                print("Пароль должен содержать минимум 8 символов.")

            elif password != password_repeat:
                print("Пароли не совпадают.")

            else:
                new_admin = User(
                    full_name=full_name.strip(),
                    login="admin",
                    password_hash=generate_password_hash(password),
                    role_id=admin_role.role_id,
                    outlet_id=None,
                    is_active=True
                )

                db.session.add(new_admin)
                db.session.commit()

                print("Администратор успешно создан!")
                print("Логин: admin")