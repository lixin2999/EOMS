"""超级管理员初始化脚本回归测试。"""

from __future__ import annotations

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.core.errors import BusinessRuleError
from app.core.security import hash_password, verify_password
from app.db.base import Base
from app.models.iam import AuditLog, Company, Dept, Permission, Role, RolePermission, User
from app.services.iam.bootstrap import APIS, MENUS, ROLE_SPECS
from scripts.create_super_admin import ensure_super_admin


def test_create_super_admin_bootstraps_empty_schema_and_is_idempotent():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        first = ensure_super_admin(
            db,
            company_code="eoms",
            company_name="示例运营公司",
            username="Admin",
            password="Strong@2026",
            real_name="系统管理员",
            email="admin@example.com",
        )
        assert first.company_created and first.department_created and first.user_created
        user = db.get(User, first.user_id)
        assert user is not None
        assert user.username == "admin"
        assert user.company_id == first.company_id
        assert user.is_super is True
        assert user.status == "ACTIVE"
        assert user.first_login is False
        assert user.password_updated_at is not None
        assert verify_password("Strong@2026", user.password_hash, username="admin")
        department = db.get(Dept, user.dept_id)
        assert department is not None and department.code == "HQ" and department.path == f"/{department.id}/"
        roles = db.execute(select(Role).where(Role.is_builtin.is_(True))).scalars().all()
        assert {role.code for role in roles} == {item[0] for item in ROLE_SPECS}
        permissions = db.execute(select(func.count()).select_from(Permission)).scalar_one()
        assert permissions == len(MENUS) + len(APIS)
        admin_role = next(role for role in roles if role.code == "ADMIN")
        assert admin_role.id in user.role_ids
        assert db.execute(
            select(func.count()).select_from(RolePermission).where(RolePermission.role_id == admin_role.id)
        ).scalar_one() == permissions
        assert db.execute(select(func.count()).select_from(RolePermission)).scalar_one() > permissions
        assert db.execute(select(func.count()).select_from(AuditLog)).scalar_one() == 1

        original_hash = user.password_hash
        original_version = user.version
        second = ensure_super_admin(
            db,
            company_code="EOMS",
            company_name="忽略重复公司名",
            username="admin",
            password="Ignored@2026",
        )
        assert not second.company_created and not second.department_created
        assert not second.user_created and not second.user_updated and not second.password_reset
        assert user.password_hash == original_hash and user.version == original_version
        assert db.execute(select(func.count()).select_from(User)).scalar_one() == 1
        assert db.execute(select(func.count()).select_from(AuditLog)).scalar_one() == 1

        reset = ensure_super_admin(
            db,
            company_code="EOMS",
            username="ADMIN",
            password="Replacement@2027",
            reset_password=True,
        )
        assert reset.password_reset and reset.user_updated is False
        assert verify_password("Replacement@2027", user.password_hash, username="admin")
        assert not verify_password("Strong@2026", user.password_hash, username="admin")
        assert user.version == original_version + 1
        assert db.execute(select(func.count()).select_from(AuditLog)).scalar_one() == 2
    engine.dispose()


def test_create_super_admin_promotes_existing_user_without_changing_password():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        company = Company(name="已有公司", code="EXISTING", status="ACTIVE")
        db.add(company)
        db.flush()
        department = Dept(company_id=company.id, name="总部", code="HQ", path="/")
        db.add(department)
        db.flush()
        original_hash = hash_password("Original@2026", username="operator")
        user = User(
            company_id=company.id,
            dept_id=department.id,
            username="operator",
            password_hash=original_hash,
            real_name="现有账号",
            role_ids=[],
            status="DISABLED",
            is_super=False,
            first_login=True,
        )
        db.add(user)
        db.flush()

        result = ensure_super_admin(db, company_code="EXISTING", username="operator")
        assert result.user_updated and not result.password_reset and not result.user_created
        assert user.is_super is True and user.status == "ACTIVE" and user.first_login is False
        assert user.password_hash == original_hash and user.role_ids
        assert user.version == 2
    engine.dispose()


def test_create_super_admin_rejects_cross_company_username_and_weak_password():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        company = Company(name="第一公司", code="FIRST", status="ACTIVE")
        db.add(company)
        db.flush()
        db.add(
            User(
                company_id=company.id,
                username="taken",
                password_hash="unused",
                real_name="已有账号",
                role_ids=[],
                status="ACTIVE",
            )
        )
        db.flush()
        try:
            ensure_super_admin(
                db,
                company_code="SECOND",
                company_name="第二公司",
                username="taken",
                password="Strong@2026",
            )
        except BusinessRuleError as exc:
            assert "其他公司" in str(exc) or "已存在" in str(exc)
        else:
            raise AssertionError("不得跨公司接管用户名")
        assert db.execute(select(Company).where(Company.code == "SECOND")).scalar_one_or_none() is None

        try:
            ensure_super_admin(
                db,
                company_code="THIRD",
                company_name="第三公司",
                username="newadmin",
                password="weak",
            )
        except BusinessRuleError as exc:
            assert "密码" in str(exc)
        else:
            raise AssertionError("弱密码必须被拒绝")
        assert db.execute(select(Company).where(Company.code == "THIRD")).scalar_one_or_none() is None
        assert db.execute(select(func.count()).select_from(Permission)).scalar_one() == 0
    engine.dispose()


def test_create_super_admin_requires_migrated_schema():
    engine = create_engine("sqlite:///:memory:")
    with Session(engine) as db:
        try:
            ensure_super_admin(
                db,
                company_code="EOMS",
                company_name="示例公司",
                username="admin",
                password="Strong@2026",
            )
        except BusinessRuleError as exc:
            assert "alembic upgrade head" in str(exc)
        else:
            raise AssertionError("缺少数据表时应给出迁移提示")
    engine.dispose()
