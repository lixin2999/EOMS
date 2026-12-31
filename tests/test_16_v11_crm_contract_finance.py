"""V1.1 增量回归：客户管理 CRM、统一合同中心、应收应付/核销/账龄、扩展报表与权限。

全部用例基于 session 级种子库，写操作使用唯一后缀自建数据，避免污染既有种子与用例。
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from tests.helpers import approve_instance, pending_task, upload_png


# ------------------------------------------------------------------ 通用辅助
def _ok(response) -> dict:
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["code"] == 0, body
    return body["data"]


def _err(response, status: int, msg: str, code: int | None = None) -> dict:
    assert response.status_code == status, response.text
    body = response.json()
    assert body.get("code") != 0, body
    if code is not None:
        assert body["code"] == code, body
    assert msg in str(body.get("msg") or ""), body
    return body


def _uid() -> str:
    return uuid.uuid4().hex[:8]


def _create_customer(client, headers, **overrides) -> dict:
    suffix = _uid()
    payload = {
        "name": f"测试客户-{suffix}",
        "type": "ENTERPRISE",
        "level": "B",
        "status": "ACTIVE",
        "credit_limit": "10000",
        "payment_term_days": 30,
        "contact": "测试联系人",
        "phone": f"139{uuid.uuid4().int % 100000000:08d}",
    }
    payload.update(overrides)
    return _ok(client.post("/api/v1/customers", json=payload, headers=headers))


def _reject_instance(client, headers_list, instance_id: int) -> None:
    for headers in headers_list:
        task = pending_task(client, headers, instance_id)
        if task is not None:
            response = client.post(
                f"/api/v1/workflow/instances/{instance_id}/actions",
                json={"action": "REJECT", "task_id": task["id"], "comment": "驳回"},
                headers=headers,
            )
            assert response.status_code == 200, response.text
            return
    raise AssertionError(f"流程实例 {instance_id} 没有可驳回的待办")


def _outsider_headers(outsider) -> dict[str, str]:
    from app.core.security import create_token
    from app.db.session import SessionLocal
    from app.models.iam import User

    with SessionLocal() as db:
        user = db.execute(select(User).where(User.id == outsider["user_id"])).scalar_one()
        password_ts = int(user.password_updated_at.timestamp()) if user.password_updated_at else 0
        token, _, _ = create_token(
            user.id, user.username, user.company_id, user.is_super, "access", password_ts
        )
    return {"Authorization": f"Bearer {token}"}


def _fresh_auditor_headers() -> dict[str, str]:
    """审计员独立令牌：避免 test_02_auth 注销旧令牌后 session 缓存令牌被拉黑。"""
    from app.core.security import create_token
    from app.db.session import SessionLocal
    from app.models.iam import User

    with SessionLocal() as db:
        user = db.execute(select(User).where(User.username == "auditor")).scalar_one()
        password_ts = int(user.password_updated_at.timestamp()) if user.password_updated_at else 0
        token, _, _ = create_token(
            user.id, user.username, user.company_id, user.is_super, "access", password_ts
        )
    return {"Authorization": f"Bearer {token}"}


def _audit_logs(client, finance_headers, **params) -> list[dict]:
    data = _ok(
        client.get(
            "/api/v1/iam/audit-logs",
            params={"page": 1, "page_size": 100, **params},
            headers=finance_headers,
        )
    )
    return list(data["items"])


@pytest.fixture(scope="module")
def seed_customers(client, auth) -> dict[str, dict]:
    data = _ok(
        client.get(
            "/api/v1/customers",
            params={"page": 1, "page_size": 100},
            headers=auth("director"),
        )
    )
    return {item["code"]: item for item in data["items"] if item.get("code")}


@pytest.fixture(scope="module")
def seed_vendor_id(client, auth) -> int:
    data = _ok(
        client.get(
            "/api/v1/vendors",
            params={"page": 1, "page_size": 100},
            headers=auth("purchase"),
        )
    )
    for item in data["items"]:
        if item.get("name") == "华建劳务有限公司":
            return int(item["id"])
    raise AssertionError("未找到种子供应商")


# ================================================================== 客户档案与查重
def test_customer_profile_dedup_similarity_and_validation(client, auth, demo, seed_customers):
    mgr = auth("manager")
    c001 = seed_customers["C001"]

    suffix = _uid()
    created = _create_customer(
        client,
        mgr,
        name=f"华东建设集团测试{suffix}",
        short_name=f"测试{suffix}",
        industry="建筑工程",
        tax_no=f"9131{suffix.upper()}",
        level="A",
        credit_limit="200000",
        payment_term_days=30,
        owner_user_id=demo["users"]["manager"],
        tags=[f"测试标签{suffix}"],
    )
    assert created["code"].startswith("CUS")
    assert created["type"] == "ENTERPRISE"
    assert created["owner_user_id"] == demo["users"]["manager"]
    assert created["status"] == "ACTIVE"
    assert int(created["version"]) == 1
    assert float(created["credit_limit"]) == 200000.0
    # 名称前缀「华东建设」模糊命中种子客户 C001
    assert created["similar_customers"]
    assert any(item["id"] == c001["id"] for item in created["similar_customers"])

    # 重名 / 重复税号 / 个人客户姓名+手机重复
    _err(
        client.post(
            "/api/v1/customers",
            json={"name": created["name"], "type": "ENTERPRISE"},
            headers=mgr,
        ),
        409,
        "客户名称已存在",
        1005,
    )
    _err(
        client.post(
            "/api/v1/customers",
            json={"name": f"另一客户{suffix}", "tax_no": created["tax_no"]},
            headers=mgr,
        ),
        409,
        "统一社会信用代码已存在",
        1005,
    )
    person_name = f"个人客户{suffix}"
    person_phone = f"139{uuid.uuid4().int % 100000000:08d}"
    person = _create_customer(
        client,
        mgr,
        name=person_name,
        type="PERSON",
        phone=person_phone,
        tax_no=None,
    )
    assert person["type"] == "PERSON"
    _err(
        client.post(
            "/api/v1/customers",
            json={"name": person_name, "type": "PERSON", "phone": person_phone},
            headers=mgr,
        ),
        409,
        "客户名称已存在",
        1005,
    )

    # 负责人/状态/类型/等级校验
    _err(
        client.post(
            "/api/v1/customers",
            json={"name": f"无效负责人{suffix}", "owner_user_id": 99999999},
            headers=mgr,
        ),
        422,
        "客户负责人不存在或已停用",
        3000,
    )
    _err(
        client.post(
            "/api/v1/customers",
            json={"name": f"非法状态{suffix}", "status": "DORMANT"},
            headers=mgr,
        ),
        422,
        "新建客户状态只能为潜在或活跃",
        3000,
    )
    _err(
        client.post(
            "/api/v1/customers",
            json={"name": f"非法类型{suffix}", "type": "UNKNOWN"},
            headers=mgr,
        ),
        422,
        "客户类型非法",
        3000,
    )
    _err(
        client.post(
            "/api/v1/customers",
            json={"name": f"负数授信{suffix}", "credit_limit": "-1"},
            headers=mgr,
        ),
        422,
        "信用额度不能为负数",
        3000,
    )

    # 建档查重优先级：名称 / 税号 / 手机哈希 / 模糊提示
    check = _ok(
        client.get(
            "/api/v1/customers/duplicate-check",
            params={"name": c001["name"]},
            headers=mgr,
        )
    )
    assert any(item["id"] == c001["id"] and item["match"] == "SAME_NAME" for item in check)

    check_tax = _ok(
        client.get(
            "/api/v1/customers/duplicate-check",
            params={"tax_no": "91310000MA1C001A01"},
            headers=mgr,
        )
    )
    assert any(item["id"] == c001["id"] and item["match"] == "SAME_TAX_NO" for item in check_tax)

    check_person = _ok(
        client.get(
            "/api/v1/customers/duplicate-check",
            params={"name": person_name, "phone": person_phone, "customer_type": "PERSON"},
            headers=mgr,
        )
    )
    assert any(item["id"] == person["id"] and item["match"] == "SAME_PHONE" for item in check_person)

    # 名称+税号同时命中时按顺序被税号覆盖
    check_precedence = _ok(
        client.get(
            "/api/v1/customers/duplicate-check",
            params={"name": created["name"], "tax_no": created["tax_no"]},
            headers=mgr,
        )
    )
    assert any(item["id"] == created["id"] and item["match"] == "SAME_TAX_NO" for item in check_precedence)

    check_similar = _ok(
        client.get(
            "/api/v1/customers/duplicate-check",
            params={"name": "华东建设集团另行查询"},
            headers=mgr,
        )
    )
    assert any(item["id"] == c001["id"] and item["match"] == "SIMILAR" for item in check_similar)


# ================================================================== 列表/标签/导出/权限
def test_customer_list_tags_export_and_permissions(client, auth, seed_customers):
    mgr = auth("manager")
    finance = auth("finance")
    sales = auth("sales")
    c001 = seed_customers["C001"]

    tags = _ok(client.get("/api/v1/customers/tags", headers=mgr))
    assert any(tag["name"] == "战略客户" for tag in tags)
    strategic = next(tag for tag in tags if tag["name"] == "战略客户")

    by_name = _ok(
        client.get(
            "/api/v1/customers",
            params={"tag": "战略客户", "page": 1, "page_size": 100},
            headers=mgr,
        )
    )
    assert any(item["id"] == c001["id"] for item in by_name["items"])
    assert all(
        "战略客户" in _ok(client.get(f"/api/v1/customers/{item['id']}", headers=mgr))["tags"]
        for item in by_name["items"]
    )

    by_id = _ok(
        client.get(
            "/api/v1/customers",
            params={"tag": str(strategic["id"]), "page": 1, "page_size": 100},
            headers=mgr,
        )
    )
    assert {item["id"] for item in by_id["items"]} >= {c001["id"]}

    director = auth("director")
    keyword = _ok(
        client.get(
            "/api/v1/customers",
            params={"keyword": "星海数据", "page": 1, "page_size": 100},
            headers=director,
        )
    )
    assert any(item["code"] == "C002" for item in keyword["items"])

    lead_only = _ok(
        client.get(
            "/api/v1/customers",
            params={"status": "LEAD", "page": 1, "page_size": 100},
            headers=director,
        )
    )
    assert lead_only["items"]
    assert all(item["status"] == "LEAD" for item in lead_only["items"])

    # 自定义标签：创建 / 重名冲突 / 绑定后按标签筛选与导出
    tag_name = f"自定义标签-{_uid()}"
    tag = _ok(client.post("/api/v1/customers/tags", json={"name": tag_name}, headers=mgr))
    assert tag["name"] == tag_name
    _err(
        client.post("/api/v1/customers/tags", json={"name": tag_name}, headers=mgr),
        409,
        "标签已存在",
        1005,
    )
    cust = _create_customer(client, mgr, tags=[tag_name])
    tagged = _ok(
        client.get(
            "/api/v1/customers",
            params={"tag": tag_name, "page": 1, "page_size": 100},
            headers=mgr,
        )
    )
    assert any(item["id"] == cust["id"] for item in tagged["items"])

    exported = _ok(
        client.get(
            "/api/v1/customers/export",
            params={"tag": tag_name},
            headers=mgr,
        )
    )
    assert any(item["id"] == cust["id"] for item in exported["items"])
    logs = _audit_logs(
        client, finance, target_type="CUSTOMER", action="EXPORT_CUSTOMER"
    )
    assert any(
        (entry.get("after_json") or {}).get("filters", {}).get("tag") == tag_name
        for entry in logs
    )

    # 销售 SELF 数据域：仅可见本人客户；导出也受 SELF 约束
    sales_list = _ok(
        client.get(
            "/api/v1/customers",
            params={"page": 1, "page_size": 100},
            headers=sales,
        )
    )
    assert sales_list["items"]
    assert all(item.get("owner_name") == "钱销售" for item in sales_list["items"])
    assert c001["id"] not in {item["id"] for item in sales_list["items"]}
    sales_export = _ok(client.get("/api/v1/customers/export", headers=sales))
    assert c001["id"] not in {item["id"] for item in sales_export["items"]}

    # 权限边界
    assert client.get("/api/v1/customers", headers=auth("employee")).status_code == 403
    _err(
        client.post("/api/v1/customers", json={"name": f"财务建档-{_uid()}"}, headers=finance),
        403,
        "无权",
        1003,
    )


def test_customer_permissions_for_employee_and_outsider(client, auth, outsider):
    employee = auth("employee")
    _err(client.get("/api/v1/customers", headers=employee), 403, "无权", 1003)
    _err(client.get("/api/v1/customers/export", headers=employee), 403, "无权", 1003)

    outsider_h = _outsider_headers(outsider)
    _err(client.get("/api/v1/customers", headers=outsider_h), 403, "无权", 1003)
    _err(client.get("/api/v1/contracts", headers=outsider_h), 403, "无权", 1003)
    _err(client.get("/api/v1/finance/receivables", headers=outsider_h), 403, "无权", 1003)
    _err(client.get("/api/v1/reports/catalog", headers=outsider_h), 403, "无权", 1003)

    # 审计员具备只读权限
    auditor = _fresh_auditor_headers()
    assert client.get("/api/v1/customers", headers=auditor).status_code == 200


# ================================================================== 联系人
def test_customer_contacts_mask_plain_and_crud(client, auth):
    mgr = auth("manager")
    director = auth("director")
    finance = auth("finance")
    employee = auth("employee")

    cust = _create_customer(client, mgr)
    first = _ok(
        client.post(
            f"/api/v1/customers/{cust['id']}/contacts",
            json={
                "name": "主联系人",
                "title": "总经理",
                "phone": "13912340001",
                "email": "primary@test.cn",
                "wechat": "wx-primary",
                "is_primary": True,
            },
            headers=mgr,
        )
    )
    second = _ok(
        client.post(
            f"/api/v1/customers/{cust['id']}/contacts",
            json={
                "name": "第二联系人",
                "title": "采购经理",
                "phone": "13912340002",
                "email": "second@test.cn",
                "is_primary": True,
            },
            headers=mgr,
        )
    )
    # 新主联系人会清除旧主联系人标记
    contacts_director = _ok(
        client.get(f"/api/v1/customers/{cust['id']}/contacts", headers=director)
    )
    assert len(contacts_director) == 2
    assert contacts_director[0]["name"] == "第二联系人"
    assert contacts_director[0]["is_primary"] is True
    assert all(item["phone"] == "13912340002" or item["phone"] == "13912340001" for item in contacts_director)

    # 无明文权限：列表、详情内嵌、普通查看均为脱敏
    for headers in (mgr, finance):
        masked = _ok(client.get(f"/api/v1/customers/{cust['id']}/contacts", headers=headers))
        assert masked
        assert all("****" in item["phone"] for item in masked)
        assert all("***@" in item["email"] for item in masked)
        detail = _ok(client.get(f"/api/v1/customers/{cust['id']}", headers=headers))
        assert detail["contacts"]
        assert all("****" in item["phone"] for item in detail["contacts"])

    # 明文接口权限：财务/员工 403，董事 200 并写审计
    _err(
        client.get(f"/api/v1/customers/{cust['id']}/contacts/plain", headers=finance),
        403,
        "无权",
        1003,
    )
    _err(
        client.get(f"/api/v1/customers/{cust['id']}/contacts/plain", headers=employee),
        403,
        "无权",
        1003,
    )
    plain = _ok(
        client.get(f"/api/v1/customers/{cust['id']}/contacts/plain", headers=director)
    )
    assert {item["phone"] for item in plain} == {"13912340001", "13912340002"}
    logs = _audit_logs(
        client,
        finance,
        target_type="CUSTOMER",
        action="VIEW_CUSTOMER_CONTACT_PLAIN",
    )
    assert any(
        int(first["id"]) in ((entry.get("after_json") or {}).get("contact_ids") or [])
        for entry in logs
    )

    # 更新与停用
    updated = _ok(
        client.put(
            f"/api/v1/customers/contacts/{first['id']}",
            json={"name": "主联系人（改）", "phone": "13912340009", "remark": "更新备注"},
            headers=mgr,
        )
    )
    assert updated["name"] == "主联系人（改）"
    deleted = _ok(client.delete(f"/api/v1/customers/contacts/{second['id']}", headers=mgr))
    assert deleted["status"] == "INACTIVE"
    assert deleted["is_primary"] is False
    remaining = _ok(client.get(f"/api/v1/customers/{cust['id']}/contacts", headers=director))
    assert any(item["id"] == second["id"] and item["status"] == "INACTIVE" for item in remaining)
    assert any(item["id"] == second["id"] for item in remaining)


# ================================================================== 跟进记录与统计
def test_customer_follows_stats_and_dormant_recovery(client, auth, seed_customers):
    mgr = auth("manager")
    cust = _create_customer(client, mgr)

    follow_at = "2026-12-20T10:00:00"
    created = _ok(
        client.post(
            f"/api/v1/customers/{cust['id']}/follows",
            json={
                "way": "PHONE",
                "content": "电话沟通二期需求",
                "follow_at": follow_at,
                "next_follow_at": "2026-12-21T10:00:00",
            },
            headers=mgr,
        )
    )
    assert created["way"] == "PHONE"
    assert created["content"] == "电话沟通二期需求"
    assert created["owner_user_id"]

    # 较早的跟进不回写 last_follow_at
    _ok(
        client.post(
            f"/api/v1/customers/{cust['id']}/follows",
            json={"way": "VISIT", "content": "补录历史拜访", "follow_at": "2026-12-10T09:00:00"},
            headers=mgr,
        )
    )
    detail = _ok(client.get(f"/api/v1/customers/{cust['id']}", headers=mgr))
    assert str(detail["last_follow_at"]).startswith("2026-12-20")

    listed = _ok(client.get(f"/api/v1/customers/{cust['id']}/follows", headers=mgr))
    assert len(listed) == 2
    assert all(item.get("owner_name") == "王经理" for item in listed)

    stats = _ok(
        client.get(
            "/api/v1/customers/follows/stats",
            params={"customer_id": cust["id"]},
            headers=mgr,
        )
    )
    assert stats["total"] == 2
    assert stats["by_way"].get("PHONE") == 1
    assert stats["by_way"].get("VISIT") == 1
    assert stats["overdue_next_follow"] == 1

    # 参数与业务校验
    _err(
        client.post(
            f"/api/v1/customers/{cust['id']}/follows",
            json={"way": "INVALID", "content": "非法方式"},
            headers=mgr,
        ),
        422,
        "跟进方式非法",
        3000,
    )
    _err(
        client.post(
            f"/api/v1/customers/{cust['id']}/follows",
            json={"way": "VISIT", "content": ""},
            headers=mgr,
        ),
        422,
        "参数校验失败",
        1006,
    )
    other_contact = _ok(
        client.get(
            f"/api/v1/customers/{seed_customers['C001']['id']}/contacts",
            headers=mgr,
        )
    )[0]
    _err(
        client.post(
            f"/api/v1/customers/{cust['id']}/follows",
            json={"way": "VISIT", "content": "联系人归属错误", "contact_id": other_contact["id"]},
            headers=mgr,
        ),
        422,
        "联系人不存在",
        3000,
    )

    # DORMANT 客户新增跟进后恢复 ACTIVE
    dormant = _create_customer(client, mgr)
    _ok(client.post(f"/api/v1/customers/{dormant['id']}/deactivate", headers=mgr))
    before = _ok(client.get(f"/api/v1/customers/{dormant['id']}", headers=mgr))
    assert before["status"] == "DORMANT"
    _ok(
        client.post(
            f"/api/v1/customers/{dormant['id']}/follows",
            json={"way": "WECHAT", "content": "休眠唤醒跟进"},
            headers=mgr,
        )
    )
    after = _ok(client.get(f"/api/v1/customers/{dormant['id']}", headers=mgr))
    assert after["status"] == "ACTIVE"


# ================================================================== 资料变更审批流
def test_customer_update_change_approval_and_conflicts(client, auth, demo):
    mgr = auth("manager")
    director = auth("director")
    sales = auth("sales")
    finance = auth("finance")
    cust = _create_customer(
        client,
        mgr,
        credit_limit="100000",
        payment_term_days=30,
        owner_user_id=demo["users"]["manager"],
    )
    cid = cust["id"]

    # 1. 非关键字段直接生效，version 递增
    updated = _ok(
        client.put(
            f"/api/v1/customers/{cid}",
            json={"name": cust["name"], "intro": "更新后的客户简介", "version": 1},
            headers=mgr,
        )
    )
    assert updated["intro"] == "更新后的客户简介"
    assert int(updated["version"]) == 2
    assert updated["pending_change_instance_id"] is None

    # 2. 乐观锁冲突
    _err(
        client.put(
            f"/api/v1/customers/{cid}",
            json={"name": cust["name"], "intro": "过期版本", "version": 1},
            headers=mgr,
        ),
        409,
        "客户资料已被修改，请刷新后重试",
        1005,
    )

    # 3. 关键字段变更缺原因 / 黑名单 / 负责人变更均被拦截
    _err(
        client.put(
            f"/api/v1/customers/{cid}",
            json={"name": cust["name"], "credit_limit": "200000", "version": 2},
            headers=mgr,
        ),
        422,
        "关键资料变更需填写变更原因并提交审批",
        3000,
    )
    _err(
        client.put(
            f"/api/v1/customers/{cid}",
            json={"name": cust["name"], "status": "BLACKLIST", "version": 2},
            headers=mgr,
        ),
        422,
        "客户加入黑名单请通过拉黑流程申请审批",
        3000,
    )
    _err(
        client.put(
            f"/api/v1/customers/{cid}",
            json={"name": cust["name"], "owner_user_id": demo["users"]["sales"], "version": 2},
            headers=mgr,
        ),
        422,
        "客户负责人变更请通过交接流程",
        3000,
    )
    still = _ok(client.get(f"/api/v1/customers/{cid}", headers=mgr))
    assert float(still["credit_limit"]) == 100000.0
    assert int(still["version"]) == 2

    # 4. 携带变更原因触发 CUSTOMER_CHANGE 审批（生效前保持原值）
    pending_resp = _ok(
        client.put(
            f"/api/v1/customers/{cid}",
            json={
                "name": cust["name"],
                "credit_limit": "200000",
                "payment_term_days": 45,
                "change_reason": "调整信用额度与账期",
                "version": 2,
            },
            headers=mgr,
        )
    )
    instance_id = pending_resp["pending_change_instance_id"]
    assert instance_id
    before = _ok(client.get(f"/api/v1/customers/{cid}", headers=mgr))
    assert float(before["credit_limit"]) == 100000.0
    assert int(before["payment_term_days"]) == 30
    assert before["pending_change_instance_id"] == instance_id

    # 在途审批时再次变更 / 再次提交均冲突
    _err(
        client.put(
            f"/api/v1/customers/{cid}",
            json={
                "name": cust["name"],
                "credit_limit": "300000",
                "change_reason": "重复变更",
                "version": before["version"],
            },
            headers=mgr,
        ),
        409,
        "该客户已有进行中的资料变更审批，请等待审批完成",
        1005,
    )
    _err(
        client.post(
            f"/api/v1/customers/{cid}/submit-change",
            json={"changes": {"level": "A"}, "reason": "重复提交"},
            headers=mgr,
        ),
        409,
        "该客户已有进行中的资料变更审批，请等待审批完成",
        1005,
    )

    # 5. 审批通过后生效并同步信用额度
    handled = approve_instance(client, [mgr, director], instance_id)
    assert handled >= 2
    approved = _ok(client.get(f"/api/v1/customers/{cid}", headers=mgr))
    assert float(approved["credit_limit"]) == 200000.0
    assert int(approved["payment_term_days"]) == 45
    assert approved["pending_change_instance_id"] is None
    assert int(approved["version"]) > int(before["version"])
    credit = _ok(client.get(f"/api/v1/customers/{cid}/credit", headers=mgr))
    assert float(credit["credit_limit"]) == 200000.0
    logs = _audit_logs(client, finance, target_type="CUSTOMER", action="CUSTOMER_CHANGE_APPROVED")
    assert logs

    # 6. submit-change 校验
    _err(
        client.post(
            f"/api/v1/customers/{cid}/submit-change",
            json={"changes": {"level": "A"}},
            headers=mgr,
        ),
        422,
        "参数校验失败",
        1006,
    )
    _err(
        client.post(
            f"/api/v1/customers/{cid}/submit-change",
            json={"changes": {"level": "A"}, "reason": "x"},
            headers=mgr,
        ),
        422,
        "参数校验失败",
        1006,
    )
    _err(
        client.post(
            f"/api/v1/customers/{cid}/submit-change",
            json={"changes": {}, "reason": "无字段变更"},
            headers=mgr,
        ),
        422,
        "请提供需要变更的客户资料字段",
        3000,
    )
    _err(
        client.post(
            f"/api/v1/customers/{cid}/submit-change",
            json={"changes": {"status": "DORMANT"}, "reason": "非法状态变更"},
            headers=mgr,
        ),
        422,
        "状态变更仅支持申请加入黑名单",
        3000,
    )
    _err(
        client.post(
            f"/api/v1/customers/{cid}/submit-change",
            json={"changes": {"type": "BAD"}, "reason": "非法类型变更"},
            headers=mgr,
        ),
        422,
        "客户类型非法",
        3000,
    )
    _err(
        client.post(
            f"/api/v1/customers/{cid}/submit-change",
            json={"changes": {"level": "Z"}, "reason": "非法等级变更"},
            headers=mgr,
        ),
        422,
        "客户等级非法",
        3000,
    )

    # 7. 驳回路径：保持原值
    reject_submit = _ok(
        client.post(
            f"/api/v1/customers/{cid}/submit-change",
            json={"changes": {"level": "A"}, "reason": "申请升级客户等级"},
            headers=mgr,
        )
    )
    assert reject_submit["instance_id"]
    _reject_instance(client, [mgr, director], reject_submit["instance_id"])
    after_reject = _ok(client.get(f"/api/v1/customers/{cid}", headers=mgr))
    assert after_reject["level"] == "B"
    assert after_reject["pending_change_instance_id"] is None

    # 8. 重新提交并通过
    resubmit = _ok(
        client.post(
            f"/api/v1/customers/{cid}/submit-change",
            json={"changes": {"level": "A"}, "reason": "重新评估后升级"},
            headers=mgr,
        )
    )
    approve_instance(client, [mgr, director], resubmit["instance_id"])
    after_approve = _ok(client.get(f"/api/v1/customers/{cid}", headers=mgr))
    assert after_approve["level"] == "A"

    # 销售无权访问非本人客户
    _err(
        client.get(f"/api/v1/customers/{cid}", headers=sales),
        404,
        "客户不存在或无权访问",
        1004,
    )


# ================================================================== 黑名单
def test_customer_blacklist_flow_restore_and_guards(client, auth, demo):
    mgr = auth("manager")
    director = auth("director")
    sales = auth("sales")
    contract_h = auth("contract")
    cust = _create_customer(client, mgr)
    cid = cust["id"]

    # 权限与参数校验
    _err(
        client.post(f"/api/v1/customers/{cid}/blacklist", json={"reason": "无权限操作"}, headers=sales),
        403,
        "无权",
        1003,
    )
    _err(
        client.post(f"/api/v1/customers/{cid}/blacklist", json={"reason": "短"}, headers=director),
        422,
        "参数校验失败",
        1006,
    )
    _err(
        client.post(f"/api/v1/customers/{cid}/blacklist", json={}, headers=director),
        422,
        "参数校验失败",
        1006,
    )
    _err(
        client.post(f"/api/v1/customers/{cid}/restore", headers=director),
        422,
        "客户不在黑名单中",
        3000,
    )

    submitted = _ok(
        client.post(
            f"/api/v1/customers/{cid}/blacklist",
            json={"reason": "长期拖欠款项且拒不沟通"},
            headers=director,
        )
    )
    assert submitted["instance_id"]
    # 审批通过前仍为 ACTIVE
    assert _ok(client.get(f"/api/v1/customers/{cid}", headers=director))["status"] == "ACTIVE"
    approve_instance(client, [mgr, director], submitted["instance_id"])
    blacklisted = _ok(client.get(f"/api/v1/customers/{cid}", headers=director))
    assert blacklisted["status"] == "BLACKLIST"

    _err(
        client.post(
            f"/api/v1/customers/{cid}/blacklist",
            json={"reason": "重复拉黑测试"},
            headers=director,
        ),
        422,
        "客户已在黑名单中",
        3000,
    )
    _err(
        client.put(
            f"/api/v1/customers/{cid}",
            json={"name": blacklisted["name"], "intro": "黑名单修改"},
            headers=director,
        ),
        422,
        "黑名单客户不能修改，请先解除黑名单",
        3000,
    )
    _err(
        client.post(
            f"/api/v1/customers/{cid}/contacts",
            json={"name": "禁加联系人", "phone": "13800001111"},
            headers=director,
        ),
        422,
        "黑名单客户不能新增联系人",
        3000,
    )
    _err(
        client.post(
            f"/api/v1/customers/{cid}/submit-change",
            json={"changes": {"level": "A"}, "reason": "黑名单变更"},
            headers=director,
        ),
        422,
        "黑名单客户不能发起资料变更",
        3000,
    )
    _err(
        client.post(f"/api/v1/customers/{cid}/deactivate", headers=director),
        422,
        "黑名单客户请使用解除黑名单操作",
        3000,
    )
    _err(
        client.post(
            f"/api/v1/customers/{cid}/handover",
            json={"to_user_id": demo["users"]["sales"], "reason": "黑名单交接"},
            headers=director,
        ),
        422,
        "黑名单客户不能交接",
        3000,
    )
    _err(
        client.post(
            "/api/v1/contracts",
            json={
                "name": "黑名单客户合同",
                "category": "SALE",
                "customer_id": cid,
                "amount": "1000",
            },
            headers=contract_h,
        ),
        422,
        "黑名单客户禁止新建合同",
        3000,
    )

    # 释放到公海后不可认领
    _ok(client.post(f"/api/v1/customers/{cid}/release", headers=director))
    _err(
        client.post(f"/api/v1/customers/pool/{cid}/claim", headers=sales),
        422,
        "黑名单客户不能被认领",
        3000,
    )

    # 解除黑名单
    restored = _ok(client.post(f"/api/v1/customers/{cid}/restore", headers=director))
    assert restored["status"] == "ACTIVE"
    _err(
        client.post(f"/api/v1/customers/{cid}/restore", headers=director),
        422,
        "客户不在黑名单中",
        3000,
    )


# ================================================================== 公海/停用/释放
def test_customer_pool_deactivate_release_claim_and_blocks(client, auth, demo, seed_customers):
    mgr = auth("manager")
    sales = auth("sales")
    cust = _create_customer(client, mgr)
    cid = cust["id"]

    deactivated = _ok(client.post(f"/api/v1/customers/{cid}/deactivate", headers=mgr))
    assert deactivated["status"] == "DORMANT"

    released = _ok(client.post(f"/api/v1/customers/{cid}/release", headers=mgr))
    assert released["owner_user_id"] is None
    pool = _ok(
        client.get(
            "/api/v1/customers/pool",
            params={"page": 1, "page_size": 100, "keyword": cust["name"]},
            headers=mgr,
        )
    )
    assert any(item["id"] == cid for item in pool["items"])

    claimed = _ok(client.post(f"/api/v1/customers/pool/{cid}/claim", headers=sales))
    assert claimed["owner_user_id"] == demo["users"]["sales"]
    assert claimed["dept_id"] == demo["depts"]["MKT"]
    assert claimed["status"] == "ACTIVE"
    _err(
        client.post(f"/api/v1/customers/pool/{cid}/claim", headers=sales),
        422,
        "客户已有负责人，请通过交接流程变更",
        3000,
    )

    # 种子客户 C001 存在有效合同与进行中项目
    c001 = seed_customers["C001"]
    _err(
        client.post(f"/api/v1/customers/{c001['id']}/deactivate", headers=mgr),
        422,
        "客户存在有效合同，禁止停用或释放",
        3000,
    )
    _err(
        client.post(f"/api/v1/customers/{c001['id']}/release", headers=mgr),
        422,
        "客户存在有效合同，禁止停用或释放",
        3000,
    )

    # 仅存在进行中项目（无有效合同）的客户：禁止停用/释放
    with_proj = _create_customer(client, mgr)
    project_resp = client.post(
        "/api/v1/projects",
        json={
            "name": f"测试客户项目-{_uid()}",
            "type": "OTHER",
            "customer_id": with_proj["id"],
            "manager_id": demo["users"]["manager"],
            "dept_id": demo["depts"]["PMO"],
            "budget_amount": "1000",
            "contract_amount": "1000",
        },
        headers=mgr,
    )
    assert project_resp.status_code == 200, project_resp.text
    _err(
        client.post(f"/api/v1/customers/{with_proj['id']}/deactivate", headers=mgr),
        422,
        "客户存在进行中的项目，禁止停用或释放",
        3000,
    )
    _err(
        client.post(f"/api/v1/customers/{with_proj['id']}/release", headers=mgr),
        422,
        "客户存在进行中的项目，禁止停用或释放",
        3000,
    )


# ================================================================== 客户交接
def test_customer_handover_approval_flow(client, auth, demo):
    mgr = auth("manager")
    sales = auth("sales")
    director = auth("director")
    cust = _create_customer(
        client, mgr, owner_user_id=demo["users"]["manager"], dept_id=demo["depts"]["PMO"]
    )
    cid = cust["id"]

    _err(
        client.post(f"/api/v1/customers/{cid}/handover", json={"reason": "缺接收人"}, headers=mgr),
        422,
        "参数校验失败",
        1006,
    )
    _err(
        client.post(
            f"/api/v1/customers/{cid}/handover",
            json={"to_user_id": 99999999, "reason": "无效接收人"},
            headers=mgr,
        ),
        422,
        "接收人不存在或已停用",
        3000,
    )
    _err(
        client.post(
            f"/api/v1/customers/{cid}/handover",
            json={"to_user_id": demo["users"]["manager"], "reason": "重复负责人"},
            headers=mgr,
        ),
        422,
        "接收人与当前负责人相同",
        3000,
    )

    handover = _ok(
        client.post(
            f"/api/v1/customers/{cid}/handover",
            json={
                "to_user_id": demo["users"]["sales"],
                "reason": "按区域调整客户归属",
                "handover": {"receivables": "应收台账已移交"},
            },
            headers=mgr,
        )
    )
    assert handover["status"] == "PENDING"
    assert handover["instance_id"]
    assert handover["instance_id"]  # 审批期间不切换负责人
    assert _ok(client.get(f"/api/v1/customers/{cid}", headers=mgr))["owner_user_id"] == demo["users"]["manager"]

    handled = approve_instance(client, [sales, director], handover["instance_id"])
    assert handled >= 2
    after = _ok(client.get(f"/api/v1/customers/{cid}", headers=director))
    assert after["owner_user_id"] == demo["users"]["sales"]
    assert after["dept_id"] == demo["depts"]["MKT"]

    records = _ok(
        client.get(f"/api/v1/customers/{cid}/handovers", headers=director)
    )
    assert any(
        item["id"] == handover["id"]
        and item["status"] == "APPROVED"
        and item["from_user_name"] == "王经理"
        and item["to_user_name"] == "钱销售"
        for item in records
    )


# ================================================================== 投诉/满意度/360°/信用
def test_customer_complaints_satisfaction_overview_and_credit(client, auth, demo, seed_customers):
    mgr = auth("manager")
    ar = auth("ar")

    cust = _create_customer(client, mgr, credit_limit="1000", payment_term_days=30)
    cid = cust["id"]

    # 投诉校验与闭环
    _err(
        client.post(f"/api/v1/customers/{cid}/complaints", json={"title": " "}, headers=mgr),
        422,
        "投诉标题不能为空",
        3000,
    )
    complaint = _ok(
        client.post(
            f"/api/v1/customers/{cid}/complaints",
            json={
                "title": "交付文档缺失",
                "level": "HIGH",
                "content": "接口文档不完整",
                "due_date": "2026-12-31",
                "owner_user_id": demo["users"]["pm"],
            },
            headers=mgr,
        )
    )
    assert complaint["status"] == "OPEN"
    complaints = _ok(client.get(f"/api/v1/customers/{cid}/complaints", headers=mgr))
    assert any(item["id"] == complaint["id"] and item["owner_name"] == "张项目经理" for item in complaints)
    _err(
        client.post(
            f"/api/v1/customers/complaints/{complaint['id']}/close",
            json={"solution": "x"},
            headers=mgr,
        ),
        422,
        "请填写投诉处理方案",
        3000,
    )
    closed = _ok(
        client.post(
            f"/api/v1/customers/complaints/{complaint['id']}/close",
            json={"solution": "已补全文档并组织培训"},
            headers=mgr,
        )
    )
    assert closed["status"] == "CLOSED"
    assert closed["solution"] == "已补全文档并组织培训"
    # 已闭环再次关闭幂等
    again = _ok(
        client.post(
            f"/api/v1/customers/complaints/{complaint['id']}/close",
            json={"solution": "重复闭环"},
            headers=mgr,
        )
    )
    assert again["status"] == "CLOSED"

    # 满意度校验与登记
    for bad in (0, 6):
        _err(
            client.post(f"/api/v1/customers/{cid}/satisfactions", json={"score": bad}, headers=mgr),
            422,
            "满意度评分需在 1-5 之间",
            3000,
        )
    sat = _ok(
        client.post(
            f"/api/v1/customers/{cid}/satisfactions",
            json={
                "score": 5,
                "comment": "交付质量满意",
                "evaluator": "测试客户代表",
                "eval_date": "2026-12-20",
                "project_id": demo["project_ids"][0],
            },
            headers=mgr,
        )
    )
    assert sat["score"] == 5
    sats = _ok(client.get(f"/api/v1/customers/{cid}/satisfactions", headers=mgr))
    assert any(item["id"] == sat["id"] for item in sats)

    # 360° 视图
    overview = _ok(client.get(f"/api/v1/customers/{cid}/overview", headers=mgr))
    for key in (
        "customer",
        "contacts",
        "tags",
        "follows",
        "follow_stats",
        "credit",
        "contracts",
        "projects",
        "revenue_total",
        "receipt_total",
        "receivables",
        "complaints",
        "open_complaints",
        "satisfactions",
        "satisfaction_avg",
        "contract_amount_total",
    ):
        assert key in overview
    assert overview["satisfaction_avg"] == 5.0
    assert overview["open_complaints"] == 0
    assert overview["complaints"]

    # 信用视图：无应收 -> LOW；应收未超额度 -> LOW；超额度 -> MEDIUM；逾期>30天 -> HIGH
    credit0 = _ok(client.get(f"/api/v1/customers/{cid}/credit", headers=mgr))
    assert float(credit0["credit_limit"]) == 1000.0
    assert credit0["risk_level"] == "LOW"

    r1 = _ok(
        client.post(
            "/api/v1/finance/receivables",
            json={"customer_id": cid, "amount": "500", "due_date": (date.today() + timedelta(days=20)).isoformat()},
            headers=ar,
        )
    )
    credit1 = _ok(client.get(f"/api/v1/customers/{cid}/credit", headers=mgr))
    assert float(credit1["receivable_balance"]) == 500.0
    assert float(credit1["available"]) == 500.0
    assert credit1["over_limit"] is False
    assert credit1["risk_level"] == "LOW"

    _ok(
        client.post(
            "/api/v1/finance/receivables",
            json={"customer_id": cid, "amount": "800", "due_date": (date.today() + timedelta(days=20)).isoformat()},
            headers=ar,
        )
    )
    credit2 = _ok(client.get(f"/api/v1/customers/{cid}/credit", headers=mgr))
    assert float(credit2["receivable_balance"]) == 1300.0
    assert credit2["over_limit"] is True
    assert credit2["risk_level"] == "MEDIUM"

    _ok(
        client.post(
            "/api/v1/finance/receivables",
            json={"customer_id": cid, "amount": "100", "due_date": (date.today() - timedelta(days=40)).isoformat()},
            headers=ar,
        )
    )
    credit3 = _ok(client.get(f"/api/v1/customers/{cid}/credit", headers=mgr))
    assert float(credit3["overdue_amount"]) >= 100.0
    assert credit3["overdue_days"] > 30
    assert credit3["risk_level"] == "HIGH"

    overview2 = _ok(client.get(f"/api/v1/customers/{cid}/overview", headers=mgr))
    assert float(overview2["credit"]["receivable_balance"]) == 1400.0
    assert any(item["id"] == r1["id"] for item in overview2["receivables"])

    # 种子客户 360° 与合同列表
    c001 = seed_customers["C001"]
    c001_detail = _ok(client.get(f"/api/v1/customers/{c001['id']}", headers=mgr))
    assert "战略客户" in c001_detail["tags"]
    assert c001_detail["credit"]["risk_level"] in {"LOW", "MEDIUM", "HIGH"}
    c001_overview = _ok(client.get(f"/api/v1/customers/{c001['id']}/overview", headers=mgr))
    assert c001_overview["open_complaints"] >= 1
    assert c001_overview["contracts"]
    assert float(c001_overview["contract_amount_total"]) >= 5000000.0
    assert c001_overview["satisfactions"]
    assert 1 <= float(c001_overview["satisfaction_avg"]) <= 5

    sale_contracts = _ok(
        client.get(
            f"/api/v1/customers/{c001['id']}/contracts",
            params={"category": "SALE", "status": "EXECUTING", "page": 1, "page_size": 50},
            headers=mgr,
        )
    )
    assert sale_contracts["items"]
    assert all(item["category"] == "SALE" and item["status"] == "EXECUTING" for item in sale_contracts["items"])
    purchase_contracts = _ok(
        client.get(
            f"/api/v1/customers/{c001['id']}/contracts",
            params={"category": "PURCHASE", "page": 1, "page_size": 50},
            headers=mgr,
        )
    )
    assert all(item["category"] == "PURCHASE" for item in purchase_contracts["items"])


# ================================================================== 线索/商机/漏斗/转立项
def test_sales_pipeline_lead_opportunity_convert_and_funnel(client, auth, demo, seed_customers):
    sales = auth("sales")
    mgr = auth("manager")
    sales_mgr = auth("sales_mgr")
    director = auth("director")
    finance = auth("finance")

    # 线索阶段筛选（种子数据）
    won_leads = _ok(
        client.get(
            "/api/v1/customers/leads",
            params={"stage": "WON", "page": 1, "page_size": 100},
            headers=director,
        )
    )
    assert won_leads["items"]
    assert all(item["stage"] == "WON" for item in won_leads["items"])
    assert all(item.get("owner_name") for item in won_leads["items"])

    _err(
        client.post(
            "/api/v1/customers/leads",
            json={"name": "非法阶段线索", "stage": "BOGUS"},
            headers=sales,
        ),
        422,
        "阶段取值非法",
        3000,
    )

    # 自建 LEAD 状态客户（sales 负责人）
    customer = _create_customer(client, sales, status="LEAD")
    cid = customer["id"]

    lead = _ok(
        client.post(
            "/api/v1/customers/leads",
            json={
                "name": f"测试线索-{_uid()}",
                "customer_id": cid,
                "source": "官网表单",
                "stage": "NEW",
                "amount_est": "60000",
                "expect_date": "2027-02-01",
            },
            headers=sales,
        )
    )
    assert lead["owner_user_id"] == demo["users"]["sales"]
    assert lead["customer_name"] == customer["name"]
    _err(
        client.put(
            f"/api/v1/customers/leads/{lead['id']}",
            json={"stage": "BOGUS", "version": lead["version"]},
            headers=sales,
        ),
        422,
        "阶段取值非法",
        3000,
    )
    _err(
        client.put(
            f"/api/v1/customers/leads/{lead['id']}",
            json={"stage": "QUALIFIED", "version": 999},
            headers=sales,
        ),
        409,
        "线索已被修改，请刷新后重试",
        1005,
    )
    updated_lead = _ok(
        client.put(
            f"/api/v1/customers/leads/{lead['id']}",
            json={"stage": "QUALIFIED", "version": lead["version"]},
            headers=sales,
        )
    )
    assert updated_lead["stage"] == "QUALIFIED"
    assert int(updated_lead["version"]) == int(lead["version"]) + 1

    # 商机：传 lead_id 不传 customer_id 时继承线索客户
    _err(
        client.post(
            "/api/v1/customers/opportunities",
            json={"name": "非法阶段商机", "stage": "BOGUS"},
            headers=sales,
        ),
        422,
        "阶段取值非法",
        3000,
    )
    opp = _ok(
        client.post(
            "/api/v1/customers/opportunities",
            json={
                "lead_id": lead["id"],
                "name": f"测试商机-{_uid()}",
                "amount_est": "60000",
                "win_rate": 50,
                "stage": "QUALIFIED",
                "expect_date": "2027-03-01",
            },
            headers=sales,
        )
    )
    assert opp["customer_id"] == cid
    assert opp["lead_id"] == lead["id"]
    _err(
        client.put(
            f"/api/v1/customers/opportunities/{opp['id']}",
            json={"stage": "WON", "version": 999},
            headers=sales,
        ),
        409,
        "商机已被修改，请刷新后重试",
        1005,
    )

    brief_before = _ok(
        client.get(f"/api/v1/customers/opportunities/{opp['id']}/convert-brief", headers=sales)
    )
    assert brief_before["customer_id"] == cid
    assert brief_before["customer_name"] == customer["name"]
    assert "credit" in brief_before
    assert brief_before["historical_projects"] >= 0

    # 非赢单不可转立项
    _err(
        client.post(
            f"/api/v1/customers/opportunities/{opp['id']}/convert",
            json={"project_name": "不应立项"},
            headers=sales,
        ),
        422,
        "仅赢单商机可一键转立项",
        3000,
    )

    # 更新为 WON 时自动激活 LEAD 客户
    won = _ok(
        client.put(
            f"/api/v1/customers/opportunities/{opp['id']}",
            json={"stage": "WON", "win_rate": 100, "version": opp["version"]},
            headers=sales,
        )
    )
    assert won["stage"] == "WON"
    assert _ok(client.get(f"/api/v1/customers/{cid}", headers=sales))["status"] == "ACTIVE"

    # 未关联客户商机预览为空 / 转换报错
    no_cust_opp = _ok(
        client.post(
            "/api/v1/customers/opportunities",
            json={"name": f"无客户商机-{_uid()}", "stage": "WON", "amount_est": "1000"},
            headers=sales,
        )
    )
    assert no_cust_opp["customer_id"] is None
    assert _ok(
        client.get(
            f"/api/v1/customers/opportunities/{no_cust_opp['id']}/convert-brief", headers=sales
        )
    ) == {}
    _err(
        client.post(
            f"/api/v1/customers/opportunities/{no_cust_opp['id']}/convert",
            json={"project_name": "无客户项目"},
            headers=sales,
        ),
        422,
        "商机未关联客户，无法转立项",
        3000,
    )

    # 只能为本人负责的项目发起立项
    _err(
        client.post(
            f"/api/v1/customers/opportunities/{opp['id']}/convert",
            json={"project_name": "他人负责项目", "manager_id": demo["users"]["manager"]},
            headers=sales,
        ),
        422,
        "只能为本人负责的项目发起立项",
        3000,
    )
    project_name = f"商机转立项目-{_uid()}"
    converted = _ok(
        client.post(
            f"/api/v1/customers/opportunities/{opp['id']}/convert",
            json={
                "project_name": project_name,
                "type": "SERVICE",
                "plan_start": "2027-01-01",
                "plan_end": "2027-06-30",
                "budget_amount": "30000",
            },
            headers=sales,
        )
    )
    assert converted["opportunity"]["project_id"]
    assert converted["project"]["name"] == project_name
    assert converted["project"]["customer_id"] == cid
    assert converted["initiation"]["project_id"] == converted["project"]["id"]
    assert "risk_level" in converted["credit"]
    # 重复转立项
    _err(
        client.post(
            f"/api/v1/customers/opportunities/{opp['id']}/convert",
            json={"project_name": "重复转立项"},
            headers=sales,
        ),
        422,
        "该商机已转立项",
        3000,
    )

    # 黑名单客户禁止立项
    bl_customer = _create_customer(client, sales)
    bl_flow = _ok(
        client.post(
            f"/api/v1/customers/{bl_customer['id']}/blacklist",
            json={"reason": "测试黑名单客户立项限制"},
            headers=sales_mgr,
        )
    )
    approve_instance(client, [sales_mgr, mgr, director], bl_flow["instance_id"])
    bl_opp = _ok(
        client.post(
            "/api/v1/customers/opportunities",
            json={
                "customer_id": bl_customer["id"],
                "name": f"黑名单客户商机-{_uid()}",
                "stage": "WON",
                "amount_est": "1000",
            },
            headers=sales,
        )
    )
    _err(
        client.post(
            f"/api/v1/customers/opportunities/{bl_opp['id']}/convert",
            json={"project_name": "黑名单客户项目"},
            headers=sales,
        ),
        422,
        "黑名单客户禁止立项",
        3000,
    )

    # 漏斗统计
    funnel = _ok(client.get("/api/v1/customers/funnel", headers=director))
    for key in (
        "lead_total",
        "lead_by_stage",
        "opportunity_total",
        "opportunity_by_stage",
        "won_count",
        "won_amount",
        "win_rate",
        "avg_win_days",
    ):
        assert key in funnel
    assert funnel["lead_total"] >= 5
    assert funnel["opportunity_total"] >= 6
    assert funnel["won_count"] >= 1
    assert 0 <= float(funnel["win_rate"]) <= 1

    # 转立项审计
    logs = _audit_logs(client, finance, target_type="OPPORTUNITY", action="CONVERT_OPPORTUNITY")
    assert any((entry.get("after_json") or {}).get("project_id") == converted["project"]["id"] for entry in logs)


# ================================================================== 合同创建与校验
def test_contract_create_validation_parties_plans_and_projects(client, auth, demo, seed_customers, seed_vendor_id):
    contract_h = auth("contract")
    customer = _create_customer(client, auth("manager"))
    vendor_id = seed_vendor_id
    p0, p1 = demo["project_ids"][0], demo["project_ids"][1]

    # 类别 / 金额 / 日期 / 相对方校验
    _err(
        client.post("/api/v1/contracts", json={"name": "非法类别", "category": "BAD"}, headers=contract_h),
        422,
        "合同类别非法",
        3000,
    )
    _err(
        client.post(
            "/api/v1/contracts",
            json={"name": "负金额合同", "category": "OTHER", "amount": "-1"},
            headers=contract_h,
        ),
        422,
        "合同金额不能为负数",
        3000,
    )
    _err(
        client.post(
            "/api/v1/contracts",
            json={
                "name": "日期倒置合同",
                "category": "OTHER",
                "start_date": "2027-05-01",
                "end_date": "2027-01-01",
                "expiry_date": "2027-12-31",
            },
            headers=contract_h,
        ),
        422,
        "合同结束日期不能早于开始日期",
        3000,
    )
    _err(
        client.post(
            "/api/v1/contracts",
            json={
                "name": "到期早于生效",
                "category": "OTHER",
                "effective_date": "2027-05-01",
                "expiry_date": "2027-01-01",
            },
            headers=contract_h,
        ),
        422,
        "合同到期日不能早于生效日",
        3000,
    )
    _err(
        client.post(
            "/api/v1/contracts",
            json={"name": "无客户销售合同", "category": "SALE"},
            headers=contract_h,
        ),
        422,
        "销售合同必须关联有效客户",
        3000,
    )
    _err(
        client.post(
            "/api/v1/contracts",
            json={"name": "无供应商采购合同", "category": "PURCHASE"},
            headers=contract_h,
        ),
        422,
        "采购合同必须关联合格供应商",
        3000,
    )
    _err(
        client.post(
            "/api/v1/contracts",
            json={"name": "无相对方框架协议", "category": "FRAMEWORK"},
            headers=contract_h,
        ),
        422,
        "框架协议必须至少关联一个相对方",
        3000,
    )
    _err(
        client.post(
            "/api/v1/contracts",
            json={
                "name": "计划不等合同",
                "category": "SALE",
                "customer_id": customer["id"],
                "amount": "1000",
                "payment_plans": [{"name": "首期", "amount": "500", "plan_date": "2026-12-31"}],
            },
            headers=contract_h,
        ),
        422,
        "付款计划合计与合同金额不一致（容差 0.01）",
        3000,
    )
    _err(
        client.post(
            "/api/v1/contracts",
            json={
                "name": "分摊超额合同",
                "category": "SALE",
                "customer_id": customer["id"],
                "amount": "1000",
                "projects": [
                    {"project_id": p0, "amount_allocated": "600", "is_main": True},
                    {"project_id": p1, "amount_allocated": "500"},
                ],
            },
            headers=contract_h,
        ),
        422,
        "项目分摊金额合计不得超过合同金额",
        3000,
    )

    # 相对方反推客户，自动编号与付款计划/分摊落库
    suffix = _uid()
    created = _ok(
        client.post(
            "/api/v1/contracts",
            json={
                "name": f"框架协议-{suffix}",
                "category": "FRAMEWORK",
                "amount": "100000",
                "start_date": "2026-12-01",
                "end_date": "2027-12-01",
                "parties": [
                    {
                        "party_type": "CUSTOMER",
                        "party_id": customer["id"],
                        "role": "PARTY_A",
                        "is_main": True,
                    }
                ],
                "payment_plans": [
                    {"name": "首期款", "amount": "40000", "plan_date": "2026-12-31"},
                    {"name": "尾款", "ratio": "0.6", "plan_date": "2027-06-30"},
                ],
                "projects": [
                    {"project_id": p0, "amount_allocated": "60000", "is_main": True},
                    {"project_id": p1, "amount_allocated": "40000"},
                ],
            },
            headers=contract_h,
        )
    )
    assert created["category"] == "FRAMEWORK"
    assert created["customer_id"] == customer["id"]
    assert created["status"] == "DRAFT"
    assert "-KJ-" in created["no"]
    assert created["main_project_id"] == p0

    detail = _ok(client.get(f"/api/v1/contracts/{created['id']}", headers=contract_h))
    assert len(detail["parties"]) == 1
    assert detail["parties"][0]["party_type"] == "CUSTOMER"
    assert detail["parties"][0]["name"] == customer["name"]
    assert len(detail["payment_plans"]) == 2
    amounts = sorted(float(item["amount"]) for item in detail["payment_plans"])
    assert amounts == [40000.0, 60000.0]
    assert all(item["direction"] == "PAY" for item in detail["payment_plans"])
    assert len(detail["projects"]) == 2
    assert all(item.get("project_name") for item in detail["projects"])
    assert float(detail["allocated_amount"]) == 100000.0
    assert float(detail["unallocated_amount"]) == 0.0
    assert detail["main_project_name"]
    assert detail["customer_name"] == customer["name"]

    # 客户合同列表与分区筛选（含相对方命中的客户）
    by_customer = _ok(
        client.get(
            "/api/v1/contracts",
            params={"customer_id": customer["id"], "page": 1, "page_size": 50},
            headers=contract_h,
        )
    )
    assert any(item["id"] == created["id"] for item in by_customer["items"])

    # 供应商合同列表（兼容旧接口）
    by_vendor = _ok(
        client.get(
            f"/api/v1/vendors/{vendor_id}/contracts",
            params={"page": 1, "page_size": 20},
            headers=auth("purchase"),
        )
    )
    assert "items" in by_vendor and "total" in by_vendor


# ================================================================== 合同列表/导出/风险/详情
def test_contract_list_export_risks_detail_and_todos(client, auth, seed_customers):
    contract_h = auth("contract")
    finance = auth("finance")
    auditor = _fresh_auditor_headers()

    sale = _ok(
        client.get(
            "/api/v1/contracts",
            params={"category": "SALE", "page": 1, "page_size": 100},
            headers=contract_h,
        )
    )
    assert sale["items"]
    assert all(item["category"] == "SALE" for item in sale["items"])

    executing = _ok(
        client.get(
            "/api/v1/contracts",
            params={"status": "EXECUTING", "page": 1, "page_size": 100},
            headers=contract_h,
        )
    )
    assert executing["items"]
    assert all(item["status"] == "EXECUTING" for item in executing["items"])

    by_customer = _ok(
        client.get(
            "/api/v1/contracts",
            params={
                "customer_id": seed_customers["C001"]["id"],
                "page": 1,
                "page_size": 100,
            },
            headers=contract_h,
        )
    )
    assert any(item.get("no") == "HT-2026-DEMO-XS-0001" for item in by_customer["items"])

    keyword = _ok(
        client.get(
            "/api/v1/contracts",
            params={"keyword": "HT-2026-DEMO-XS-0001", "page": 1, "page_size": 20},
            headers=contract_h,
        )
    )
    assert any(item["no"] == "HT-2026-DEMO-XS-0001" for item in keyword["items"])

    expiring = _ok(
        client.get(
            "/api/v1/contracts",
            params={"expiring_days": 45, "page": 1, "page_size": 100},
            headers=contract_h,
        )
    )
    assert expiring["items"]
    assert all(item["status"] in {"SIGNED", "ACTIVE", "EXECUTING"} for item in expiring["items"])
    assert any(item["no"] == "HT-2026-0004" for item in expiring["items"])

    # 导出并写审计
    exported = _ok(
        client.get(
            "/api/v1/contracts/export",
            params={"category": "SALE"},
            headers=contract_h,
        )
    )
    assert exported["items"]
    assert all(item["category"] == "SALE" for item in exported["items"])
    logs = _audit_logs(
        client, finance, target_type="CONTRACT", action="EXPORT_CONTRACT"
    )
    assert any(
        (entry.get("after_json") or {}).get("filters", {}).get("category") == "SALE"
        for entry in logs
    )

    # 到期/过期风险
    risks = _ok(
        client.get(
            "/api/v1/contracts/risks",
            params={"warning_days": 45},
            headers=contract_h,
        )
    )
    assert risks
    types = {item["type"] for item in risks}
    assert "CONTRACT_EXPIRED" in types
    assert "CONTRACT_EXPIRING" in types
    for item in risks:
        assert item["level"] in {"HIGH", "MEDIUM"}
        assert item["contract_id"] and item["contract_no"] and item["message"]
        if item["type"] == "CONTRACT_EXPIRED":
            assert item["days"] < 0
        if item["type"] == "CONTRACT_EXPIRING":
            assert item["days"] >= 0
            expected_level = "HIGH" if item["days"] < 15 else "MEDIUM"
            assert item["level"] == expected_level
    assert any(item["contract_no"] == "HT-2026-0003" for item in risks)
    assert any(item["contract_no"] == "HT-2026-DEMO-XS-0003" for item in risks)

    # 种子销售合同详情结构
    detail_list = _ok(
        client.get(
            "/api/v1/contracts",
            params={"keyword": "HT-2026-DEMO-XS-0001", "page": 1, "page_size": 10},
            headers=contract_h,
        )
    )
    sale_contract = next(item for item in detail_list["items"] if item["no"] == "HT-2026-DEMO-XS-0001")
    detail = _ok(client.get(f"/api/v1/contracts/{sale_contract['id']}", headers=contract_h))
    for key in (
        "parties",
        "payment_plans",
        "projects",
        "allocated_amount",
        "unallocated_amount",
        "attachments",
        "changes",
        "payments",
        "paid_amount",
        "unpaid_amount",
        "payment_ratio",
        "customer_name",
        "owner_name",
        "file",
    ):
        assert key in detail
    assert len(detail["payment_plans"]) == 3
    assert detail["customer_name"] == seed_customers["C001"]["name"]
    assert float(detail["allocated_amount"]) == 5000000.0
    assert float(detail["unallocated_amount"]) == 0.0

    plans = _ok(client.get(f"/api/v1/contracts/{sale_contract['id']}/payment-plans", headers=contract_h))
    assert len(plans) == 3
    projects = _ok(client.get(f"/api/v1/contracts/{sale_contract['id']}/projects", headers=contract_h))
    assert projects and projects[0]["is_main"] is True
    todos = _ok(client.get(f"/api/v1/contracts/{sale_contract['id']}/todos", headers=contract_h))
    assert todos
    payments = _ok(client.get(f"/api/v1/contracts/{sale_contract['id']}/payments", headers=contract_h))
    assert isinstance(payments, list)

    # 审计员只读可导出合同
    exported_auditor = _ok(
        client.get(
            "/api/v1/contracts/export",
            params={"status": "EXECUTING"},
            headers=auditor,
        )
    )
    assert exported_auditor["items"]


# ================================================================== 合同审批/用印/状态流转
def test_contract_approval_seal_activate_status_and_escalation(client, auth, demo):
    contract_h = auth("contract")
    mgr = auth("manager")
    director = auth("director")
    sales = auth("sales")
    sales_mgr = auth("sales_mgr")
    customer = _create_customer(client, auth("manager"))
    p0 = demo["project_ids"][0]

    # 1. 50,000 元销售合同：部门负责人 + 经理两级审批通过
    start_date = (date.today() - timedelta(days=10)).isoformat()
    end_date = (date.today() + timedelta(days=200)).isoformat()
    small = _ok(
        client.post(
            "/api/v1/contracts",
            json={
                "name": f"小额销售合同-{_uid()}",
                "category": "SALE",
                "customer_id": customer["id"],
                "amount": "50000",
                "start_date": start_date,
                "end_date": end_date,
                "submit": True,
                "payment_plans": [
                    {"name": "全款", "amount": "50000", "plan_date": end_date}
                ],
            },
            headers=sales,
        )
    )
    assert small["status"] == "APPROVING"
    instance_id = small["instance_id"]
    assert instance_id
    assert "-XS-" in small["no"]
    _err(
        client.post(f"/api/v1/contracts/{small['id']}/submit", json={}, headers=contract_h),
        422,
        "仅草稿状态合同可提交审批",
        3000,
    )
    approve_instance(client, [sales_mgr, mgr], instance_id)
    signed = _ok(client.get(f"/api/v1/contracts/{small['id']}", headers=contract_h))
    assert signed["status"] == "SIGNED"

    # 2. 用印 -> EXECUTING；重复激活幂等
    sealed = _ok(
        client.post(
            f"/api/v1/contracts/{small['id']}/seal",
            json={"seal_status": "SEALED", "remark": "已完成用印"},
            headers=contract_h,
        )
    )
    assert sealed["status"] == "EXECUTING"
    assert sealed["seal_status"] == "SEALED"
    assert sealed["seal_by"]
    assert sealed["version"] == signed["version"] + 1
    activated = _ok(client.post(f"/api/v1/contracts/{small['id']}/activate", headers=contract_h))
    assert activated["status"] == "EXECUTING"
    assert activated["version"] == sealed["version"]

    # 权限：销售无用印/变更权限
    _err(
        client.post(
            f"/api/v1/contracts/{small['id']}/seal",
            json={"seal_status": "SEALED"},
            headers=sales,
        ),
        403,
        "无权",
        1003,
    )
    _err(
        client.post(
            f"/api/v1/contracts/{small['id']}/changes",
            json={"type": "CLAUSE", "after": {"remark": "越权变更"}, "reason": "越权测试"},
            headers=sales,
        ),
        403,
        "无权",
        1003,
    )

    # 3. 大额合同升级董事：仅完成前两级时仍 APPROVING，董事存在待办
    large = _ok(
        client.post(
            "/api/v1/contracts",
            json={
                "name": f"大额销售合同-{_uid()}",
                "category": "SALE",
                "customer_id": customer["id"],
                "amount": "150000",
                "start_date": start_date,
                "end_date": end_date,
                "submit": True,
            },
            headers=sales,
        )
    )
    large_inst = large["instance_id"]
    approve_instance(client, [sales_mgr, mgr], large_inst)
    still_approving = _ok(client.get(f"/api/v1/contracts/{large['id']}", headers=contract_h))
    assert still_approving["status"] == "APPROVING"
    assert pending_task(client, director, large_inst) is not None
    approve_instance(client, [director], large_inst)
    assert _ok(client.get(f"/api/v1/contracts/{large['id']}", headers=contract_h))["status"] == "SIGNED"

    # 4. 驳回退回 DRAFT；重新提交时附加风险条款 flag 再次触发董事节点
    rejected_contract = _ok(
        client.post(
            "/api/v1/contracts",
            json={
                "name": f"驳回销售合同-{_uid()}",
                "category": "SALE",
                "customer_id": customer["id"],
                "amount": "10000",
                "start_date": start_date,
                "end_date": end_date,
                "submit": True,
            },
            headers=sales,
        )
    )
    _reject_instance(client, [sales_mgr, mgr, director], rejected_contract["instance_id"])
    back_to_draft = _ok(
        client.get(f"/api/v1/contracts/{rejected_contract['id']}", headers=contract_h)
    )
    assert back_to_draft["status"] == "DRAFT"
    resubmitted = _ok(
        client.post(
            f"/api/v1/contracts/{rejected_contract['id']}/submit",
            json={"flags": ["EXCLUSIVE"]},
            headers=contract_h,
        )
    )
    assert resubmitted["status"] == "APPROVING"
    resubmit_inst = resubmitted["instance_id"]
    approve_instance(client, [sales_mgr, mgr], resubmit_inst)
    assert _ok(client.get(f"/api/v1/contracts/{rejected_contract['id']}", headers=contract_h))["status"] == "APPROVING"
    assert pending_task(client, director, resubmit_inst) is not None
    approve_instance(client, [director], resubmit_inst)
    assert _ok(client.get(f"/api/v1/contracts/{rejected_contract['id']}", headers=contract_h))["status"] == "SIGNED"

    # 5. 状态流转：非法状态 / 终止原因 / 终态保护
    _err(
        client.post(
            f"/api/v1/contracts/{small['id']}/status",
            json={"status": "BAD"},
            headers=contract_h,
        ),
        422,
        "合同状态非法",
        3000,
    )
    # 同状态幂等
    same = _ok(
        client.post(
            f"/api/v1/contracts/{small['id']}/status",
            json={"status": "EXECUTING"},
            headers=contract_h,
        )
    )
    assert same["status"] == "EXECUTING"
    _err(
        client.post(
            f"/api/v1/contracts/{small['id']}/status",
            json={"status": "TERMINATED", "reason": "短"},
            headers=contract_h,
        ),
        422,
        "终止合同必须填写原因",
        3000,
    )
    _err(
        client.post(
            f"/api/v1/contracts/{small['id']}/status",
            json={"status": "TERMINATED"},
            headers=contract_h,
        ),
        422,
        "终止合同必须填写原因",
        3000,
    )
    terminated = _ok(
        client.post(
            f"/api/v1/contracts/{small['id']}/status",
            json={"status": "TERMINATED", "reason": "双方协商提前终止"},
            headers=contract_h,
        )
    )
    assert terminated["status"] == "TERMINATED"
    _err(
        client.post(
            f"/api/v1/contracts/{small['id']}/status",
            json={"status": "ACTIVE", "reason": "恢复"},
            headers=contract_h,
        ),
        422,
        "已终止合同不能变更状态",
        3000,
    )
    _err(
        client.put(
            f"/api/v1/contracts/{small['id']}",
            json={"name": small["name"], "remark": "终态修改"},
            headers=contract_h,
        ),
        422,
        "已终止合同不能修改",
        3000,
    )
    _err(
        client.post(
            f"/api/v1/contracts/{small['id']}/seal",
            json={"seal_status": "SEALED"},
            headers=contract_h,
        ),
        422,
        "已终止或归档的合同不能办理用印",
        3000,
    )
    _err(
        client.post(f"/api/v1/contracts/{small['id']}/activate", headers=contract_h),
        422,
        "已终止或归档的合同不能激活",
        3000,
    )
    _err(
        client.post(
            f"/api/v1/contracts/{small['id']}/projects",
            json={"project_id": p0, "is_main": True, "amount_allocated": "100"},
            headers=contract_h,
        ),
        422,
        "已终止或归档的合同不能新增项目分摊",
        3000,
    )

    # 6. 采购合同 activate 直接生效并生成应付（幂等）
    purchase = _ok(
        client.post(
            "/api/v1/contracts",
            json={
                "name": f"采购合同-{_uid()}",
                "category": "PURCHASE",
                "vendor_id": int(
                    next(
                        item["id"]
                        for item in _ok(
                            client.get(
                                "/api/v1/vendors",
                                params={"page": 1, "page_size": 100},
                                headers=auth("purchase"),
                            )
                        )["items"]
                        if item["name"] == "华建劳务有限公司"
                    )
                ),
                "project_id": p0,
                "amount": "30000",
                "start_date": start_date,
                "end_date": end_date,
                "activate": True,
            },
            headers=contract_h,
        )
    )
    assert purchase["status"] == "ACTIVE"
    assert "-CG-" in purchase["no"]
    payables = _ok(
        client.get(
            "/api/v1/finance/payables",
            params={"contract_id": purchase["id"], "page": 1, "page_size": 50},
            headers=auth("finance"),
        )
    )
    assert payables["items"]
    assert any(float(item["amount"]) == 30000.0 for item in payables["items"])
    # 再次激活幂等，不重复生成应付
    _ok(client.post(f"/api/v1/contracts/{purchase['id']}/activate", headers=contract_h))
    payables_again = _ok(
        client.get(
            "/api/v1/finance/payables",
            params={"contract_id": purchase["id"], "page": 1, "page_size": 50},
            headers=auth("finance"),
        )
    )
    assert len(payables_again["items"]) == len(payables["items"])


# ================================================================== 合同更新/变更/附件/分摊
def test_contract_update_change_attachments_and_projects(client, auth, demo):
    contract_h = auth("contract")
    mgr = auth("manager")
    director = auth("director")
    sales = auth("sales")
    sales_mgr = auth("sales_mgr")
    customer = _create_customer(client, auth("manager"))
    p0, p1 = demo["project_ids"][0], demo["project_ids"][1]

    # 草稿更新 + 版本冲突 + 提交时计划合计校验
    draft = _ok(
        client.post(
            "/api/v1/contracts",
            json={
                "name": f"草稿合同-{_uid()}",
                "category": "SALE",
                "customer_id": customer["id"],
                "amount": "1000",
                "start_date": "2026-12-01",
                "end_date": "2027-12-01",
                "payment_plans": [{"name": "全款", "amount": "1000", "plan_date": "2027-01-01"}],
            },
            headers=contract_h,
        )
    )
    updated_draft = _ok(
        client.put(
            f"/api/v1/contracts/{draft['id']}",
            json={
                "name": draft["name"],
                "amount": "2000",
                "remark": "草稿金额调整",
                "version": draft["version"],
            },
            headers=contract_h,
        )
    )
    assert float(updated_draft["amount"]) == 2000.0
    assert updated_draft["remark"] == "草稿金额调整"
    assert int(updated_draft["version"]) == int(draft["version"]) + 1
    _err(
        client.put(
            f"/api/v1/contracts/{draft['id']}",
            json={"name": draft["name"], "remark": "旧版本", "version": draft["version"]},
            headers=contract_h,
        ),
        409,
        "合同已被修改，请刷新后重试",
        1005,
    )
    # 金额已改但付款计划合计仍为 1000，提交时应被拦截
    _err(
        client.post(f"/api/v1/contracts/{draft['id']}/submit", json={}, headers=contract_h),
        422,
        "付款计划合计与合同金额不一致（容差 0.01）",
        3000,
    )

    # 执行中合同更新：关键字段需走变更，非关键字段直接改
    executing = _ok(
        client.post(
            "/api/v1/contracts",
            json={
                "name": f"执行中合同-{_uid()}",
                "category": "SALE",
                "customer_id": customer["id"],
                "amount": "50000",
                "start_date": "2026-12-01",
                "end_date": "2027-12-01",
                "submit": True,
            },
            headers=sales,
        )
    )
    approve_instance(client, [sales_mgr, mgr, director], executing["instance_id"])
    _ok(
        client.post(
            f"/api/v1/contracts/{executing['id']}/seal",
            json={"seal_status": "SEALED"},
            headers=contract_h,
        )
    )
    executing_detail = _ok(client.get(f"/api/v1/contracts/{executing['id']}", headers=contract_h))
    assert executing_detail["status"] == "EXECUTING"
    _err(
        client.put(
            f"/api/v1/contracts/{executing['id']}",
            json={
                "name": executing["name"],
                "amount": "60000",
                "version": executing_detail["version"],
            },
            headers=contract_h,
        ),
        422,
        "执行中合同的关键字段变更请通过合同变更流程处理",
        3000,
    )
    # 非关键字段（备注）直接更新
    remark_updated = _ok(
        client.put(
            f"/api/v1/contracts/{executing['id']}",
            json={
                "name": executing["name"],
                "remark": "补充履约备注",
                "version": executing_detail["version"],
            },
            headers=contract_h,
        )
    )
    assert remark_updated["remark"] == "补充履约备注"

    # 变更校验
    _err(
        client.post(
            f"/api/v1/contracts/{draft['id']}/changes",
            json={"type": "AMOUNT", "after": {"amount": "3000"}, "reason": "草稿不可变更"},
            headers=contract_h,
        ),
        422,
        "仅已签署或执行中的合同可发起变更",
        3000,
    )
    _err(
        client.post(
            f"/api/v1/contracts/{executing['id']}/changes",
            json={"type": "BAD", "after": {"amount": "1"}, "reason": "非法类型"},
            headers=contract_h,
        ),
        422,
        "变更类型非法",
        3000,
    )
    _err(
        client.post(
            f"/api/v1/contracts/{executing['id']}/changes",
            json={"type": "AMOUNT", "after": {}, "reason": "缺金额"},
            headers=contract_h,
        ),
        422,
        "金额变更必须提供变更后金额",
        3000,
    )
    _err(
        client.post(
            f"/api/v1/contracts/{executing['id']}/changes",
            json={"type": "SCHEDULE", "after": {}, "reason": "缺日期"},
            headers=contract_h,
        ),
        422,
        "工期变更必须提供变更后的日期",
        3000,
    )
    _err(
        client.post(
            f"/api/v1/contracts/{executing['id']}/changes",
            json={"type": "CLAUSE", "after": {}, "reason": "缺条款"},
            headers=contract_h,
        ),
        422,
        "请提供需要变更的合同字段",
        3000,
    )
    _err(
        client.post(
            f"/api/v1/contracts/{executing['id']}/changes",
            json={"type": "AMOUNT", "after": {"amount": "1"}},
            headers=contract_h,
        ),
        422,
        "参数校验失败",
        1006,
    )

    # 立即生效变更 submit=false
    immediate_change = _ok(
        client.post(
            f"/api/v1/contracts/{executing['id']}/changes",
            json={
                "type": "AMOUNT",
                "after": {"amount": "60000"},
                "reason": "补充服务范围",
                "effective_date": "2026-12-15",
                "submit": False,
            },
            headers=contract_h,
        )
    )
    assert immediate_change["status"] == "APPROVED"
    immediate_contract = _ok(client.get(f"/api/v1/contracts/{executing['id']}", headers=contract_h))
    assert float(immediate_contract["amount"]) == 60000.0
    assert immediate_contract["status"] == "EXECUTING"

    # 审批类变更 submit=true：CHANGING -> 审批通过后应用并恢复 EXECUTING
    pending_change = _ok(
        client.post(
            f"/api/v1/contracts/{executing['id']}/changes",
            json={
                "type": "AMOUNT",
                "after": {"amount": "70000"},
                "reason": "增加交付内容",
            },
            headers=contract_h,
        )
    )
    assert pending_change["status"] == "APPROVING"
    change_instance = pending_change["instance_id"]
    changing = _ok(client.get(f"/api/v1/contracts/{executing['id']}", headers=contract_h))
    assert changing["status"] == "CHANGING"
    assert float(changing["amount"]) == 60000.0
    _err(
        client.post(
            f"/api/v1/contracts/{executing['id']}/changes",
            json={"type": "CLAUSE", "after": {"remark": "审批中变更"}, "reason": "不允许并发"},
            headers=contract_h,
        ),
        422,
        "仅已签署或执行中的合同可发起变更",
        3000,
    )
    approve_instance(client, [sales_mgr, mgr, director], change_instance)
    changed = _ok(client.get(f"/api/v1/contracts/{executing['id']}", headers=contract_h))
    assert changed["status"] == "EXECUTING"
    assert float(changed["amount"]) == 70000.0
    changes = _ok(client.get(f"/api/v1/contracts/{executing['id']}/changes", headers=contract_h))
    assert len(changes) >= 2
    assert any(
        item["id"] == pending_change["id"]
        and item["status"] == "APPROVED"
        and item["applicant_name"]
        for item in changes
    )

    # 驳回变更：合同回到变更前状态，字段保持
    reject_change = _ok(
        client.post(
            f"/api/v1/contracts/{executing['id']}/changes",
            json={
                "type": "CLAUSE",
                "after": {"remark": "被驳回的条款变更"},
                "reason": "测试变更驳回",
            },
            headers=contract_h,
        )
    )
    _reject_instance(client, [sales_mgr, mgr, director], reject_change["instance_id"])
    reverted = _ok(client.get(f"/api/v1/contracts/{executing['id']}", headers=contract_h))
    assert reverted["status"] == "EXECUTING"
    assert reverted["remark"] == "补充履约备注"
    changes_after = _ok(client.get(f"/api/v1/contracts/{executing['id']}/changes", headers=contract_h))
    assert any(item["id"] == reject_change["id"] and item["status"] == "REJECTED" for item in changes_after)

    # 附件上传
    file_id = upload_png(client, contract_h, name=f"contract-{_uid()}.png")
    attachment = _ok(
        client.post(
            f"/api/v1/contracts/{executing['id']}/attachments",
            json={"type": "正本", "file_id": file_id, "version": 1},
            headers=contract_h,
        )
    )
    assert attachment["file_id"] == file_id
    assert attachment["file"]["id"] == file_id
    assert attachment["uploader_name"]
    attachments = _ok(client.get(f"/api/v1/contracts/{executing['id']}/attachments", headers=contract_h))
    assert any(item["id"] == attachment["id"] for item in attachments)
    with_file = _ok(client.get(f"/api/v1/contracts/{executing['id']}", headers=contract_h))
    assert with_file["file"]["id"] == file_id
    assert with_file["attachments"]

    # 项目分摊：超合同额拦截 / 主项目切换 / upsert
    first_link = _ok(
        client.post(
            f"/api/v1/contracts/{executing['id']}/projects",
            json={"project_id": p0, "is_main": True, "amount_allocated": "40000", "remark": "主项目"},
            headers=contract_h,
        )
    )
    assert first_link["is_main"] is True
    assert first_link["project_name"]
    _err(
        client.post(
            f"/api/v1/contracts/{executing['id']}/projects",
            json={"project_id": p1, "is_main": False, "amount_allocated": "40000"},
            headers=contract_h,
        ),
        422,
        "项目分摊金额合计不得超过合同金额",
        3000,
    )
    second_link = _ok(
        client.post(
            f"/api/v1/contracts/{executing['id']}/projects",
            json={"project_id": p1, "is_main": False, "amount_allocated": "30000"},
            headers=contract_h,
        )
    )
    assert second_link["is_main"] is False
    links = _ok(client.get(f"/api/v1/contracts/{executing['id']}/projects", headers=contract_h))
    assert len(links) == 2
    assert any(item["project_id"] == p0 and item["is_main"] for item in links)
    # 同项目 upsert 更新金额并设为唯一主项目
    upsert = _ok(
        client.post(
            f"/api/v1/contracts/{executing['id']}/projects",
            json={"project_id": p1, "is_main": True, "amount_allocated": "20000", "remark": "切换主项目"},
            headers=contract_h,
        )
    )
    assert upsert["is_main"] is True
    links2 = _ok(client.get(f"/api/v1/contracts/{executing['id']}/projects", headers=contract_h))
    assert len(links2) == 2
    assert sum(1 for item in links2 if item["is_main"]) == 1
    detail = _ok(client.get(f"/api/v1/contracts/{executing['id']}", headers=contract_h))
    assert detail["main_project_id"] == p1
    assert float(detail["allocated_amount"]) == 60000.0
    assert float(detail["unallocated_amount"]) == 10000.0

    # 终止类变更
    terminated_change = _ok(
        client.post(
            f"/api/v1/contracts/{executing['id']}/changes",
            json={"type": "TERMINATE", "reason": "项目提前终止", "submit": False},
            headers=contract_h,
        )
    )
    assert terminated_change["status"] == "APPROVED"
    terminated = _ok(client.get(f"/api/v1/contracts/{executing['id']}", headers=contract_h))
    assert terminated["status"] == "TERMINATED"

    # 归档状态：禁止更新与新增附件
    archived = _ok(
        client.post(
            f"/api/v1/contracts/{draft['id']}/status",
            json={"status": "ARCHIVED", "reason": "资料归档保存"},
            headers=contract_h,
        )
    )
    assert archived["status"] == "ARCHIVED"
    _err(
        client.put(
            f"/api/v1/contracts/{draft['id']}",
            json={"name": draft["name"], "remark": "归档后修改", "version": archived["version"]},
            headers=contract_h,
        ),
        422,
        "已归档合同不能修改",
        3000,
    )
    _err(
        client.post(
            f"/api/v1/contracts/{draft['id']}/attachments",
            json={"type": "正本", "file_id": file_id, "version": 1},
            headers=contract_h,
        ),
        422,
        "已归档合同不能新增附件",
        3000,
    )


# ================================================================== 应收/收款/核销
def test_finance_receivable_receipt_fifo_partial_advance_cancel(client, auth, demo):
    ar = auth("ar")
    mgr = auth("manager")
    p0 = demo["project_ids"][0]

    customer = _create_customer(client, mgr, payment_term_days=30)
    cid = customer["id"]
    _err(
        client.post(
            "/api/v1/finance/receivables",
            json={"customer_id": 99999999, "amount": "100"},
            headers=ar,
        ),
        422,
        "客户不存在",
        3000,
    )
    for bad_amount in ("0", "-10"):
        _err(
            client.post(
                "/api/v1/finance/receivables",
                json={"customer_id": cid, "amount": bad_amount},
                headers=ar,
            ),
            422,
            "应收金额必须大于 0",
            3000,
        )
    created = _ok(
        client.post(
            "/api/v1/finance/receivables",
            json={"customer_id": cid, "amount": "1000", "remark": "默认账期应收"},
            headers=ar,
        )
    )
    expected_due = (date.today() + timedelta(days=30)).isoformat()
    assert created["due_date"] == expected_due
    assert created["status"] == "OPEN"
    assert float(created["received_amount"]) == 0.0

    listed = _ok(
        client.get(
            "/api/v1/finance/receivables",
            params={"customer_id": cid, "status": "OPEN", "page": 1, "page_size": 50},
            headers=ar,
        )
    )
    row = next(item for item in listed["items"] if item["id"] == created["id"])
    assert row["customer_name"] == customer["name"]
    assert float(row["open_amount"]) == 1000.0
    assert "contract_no" in row and "project_name" in row
    detail = _ok(client.get(f"/api/v1/finance/receivables/{created['id']}", headers=ar))
    assert detail["customer_name"] == customer["name"]
    assert float(detail["open_amount"]) == 1000.0

    # FIFO + 部分核销 + 多收挂预收
    fifo_customer = _create_customer(client, mgr)
    fc = fifo_customer["id"]
    r1 = _ok(
        client.post(
            "/api/v1/finance/receivables",
            json={"customer_id": fc, "amount": "300", "due_date": "2099-12-27"},
            headers=ar,
        )
    )
    r2 = _ok(
        client.post(
            "/api/v1/finance/receivables",
            json={"customer_id": fc, "amount": "200", "due_date": "2099-12-28"},
            headers=ar,
        )
    )
    _err(
        client.post(
            "/api/v1/finance/receipts",
            json={
                "project_id": p0,
                "customer_id": fc,
                "amount": "0",
                "receipt_date": "2026-12-10",
            },
            headers=ar,
        ),
        422,
        "收款金额必须大于 0",
        3000,
    )
    # 关账期间禁止登记
    _err(
        client.post(
            "/api/v1/finance/receipts",
            json={
                "project_id": p0,
                "customer_id": fc,
                "amount": "10",
                "receipt_date": "2026-10-15",
            },
            headers=ar,
        ),
        422,
        "期间 2026-10 已关账",
        3000,
    )
    receipt1 = _ok(
        client.post(
            "/api/v1/finance/receipts",
            json={
                "project_id": p0,
                "customer_id": fc,
                "amount": "400",
                "receipt_date": "2026-12-10",
                "method": "BANK",
                "remark": "第一笔回款",
            },
            headers=ar,
        )
    )
    assert receipt1["status"] == "REGISTERED"
    assert float(receipt1["advance_amount"]) == 0.0
    r1_after = _ok(client.get(f"/api/v1/finance/receivables/{r1['id']}", headers=ar))
    r2_after = _ok(client.get(f"/api/v1/finance/receivables/{r2['id']}", headers=ar))
    assert r1_after["status"] == "SETTLED"
    assert float(r1_after["received_amount"]) == 300.0
    assert r2_after["status"] == "PARTIAL"
    assert float(r2_after["received_amount"]) == 100.0
    assert float(r2_after["open_amount"]) == 100.0

    settlements = _ok(
        client.get(
            "/api/v1/finance/settlements",
            params={"biz_type": "RECEIPT", "source_id": receipt1["id"], "page": 1, "page_size": 50},
            headers=ar,
        )
    )
    assert settlements["items"]
    assert len(settlements["items"]) == 2
    assert {item["target_id"] for item in settlements["items"]} == {r1["id"], r2["id"]}
    assert {float(item["amount"]) for item in settlements["items"]} == {300.0, 100.0}
    assert all(item.get("operator_name") for item in settlements["items"])

    receipt2 = _ok(
        client.post(
            "/api/v1/finance/receipts",
            json={
                "project_id": p0,
                "customer_id": fc,
                "amount": "250",
                "receipt_date": "2026-12-11",
                "remark": "第二笔回款",
            },
            headers=ar,
        )
    )
    assert float(receipt2["advance_amount"]) == 150.0
    assert "多收 150.00 元挂预收" in receipt2["remark"]
    r2_final = _ok(client.get(f"/api/v1/finance/receivables/{r2['id']}", headers=ar))
    assert r2_final["status"] == "SETTLED"
    assert float(r2_final["received_amount"]) == 200.0
    r2_settlement = _ok(
        client.get(
            "/api/v1/finance/settlements",
            params={"biz_type": "RECEIPT", "source_id": receipt2["id"], "page": 1, "page_size": 50},
            headers=ar,
        )
    )
    assert len(r2_settlement["items"]) == 1
    assert float(r2_settlement["items"][0]["amount"]) == 100.0

    # 作废收款：恢复应收并清空预收
    cancelled = _ok(client.post(f"/api/v1/finance/receipts/{receipt2['id']}/cancel", headers=ar))
    assert cancelled["status"] == "CANCELED"
    assert float(cancelled["advance_amount"]) == 0.0
    r2_restored = _ok(client.get(f"/api/v1/finance/receivables/{r2['id']}", headers=ar))
    assert r2_restored["status"] == "PARTIAL"
    assert float(r2_restored["received_amount"]) == 100.0
    r2_settlement_empty = _ok(
        client.get(
            "/api/v1/finance/settlements",
            params={"biz_type": "RECEIPT", "source_id": receipt2["id"], "page": 1, "page_size": 50},
            headers=ar,
        )
    )
    assert r2_settlement_empty["total"] == 0

    # 指定应收单核销：优先核销指定单，多收挂预收
    specified_customer = _create_customer(client, mgr)
    sc = specified_customer["id"]
    r3 = _ok(
        client.post(
            "/api/v1/finance/receivables",
            json={"customer_id": sc, "amount": "100", "due_date": "2099-12-29"},
            headers=ar,
        )
    )
    r4 = _ok(
        client.post(
            "/api/v1/finance/receivables",
            json={"customer_id": sc, "amount": "50", "due_date": "2099-12-30"},
            headers=ar,
        )
    )
    receipt_specified = _ok(
        client.post(
            "/api/v1/finance/receipts",
            json={
                "project_id": p0,
                "customer_id": sc,
                "receivable_id": r4["id"],
                "amount": "80",
                "receipt_date": "2026-12-12",
            },
            headers=ar,
        )
    )
    assert float(receipt_specified["advance_amount"]) == 30.0
    r4_after = _ok(client.get(f"/api/v1/finance/receivables/{r4['id']}", headers=ar))
    r3_after = _ok(client.get(f"/api/v1/finance/receivables/{r3['id']}", headers=ar))
    assert r4_after["status"] == "SETTLED"
    assert float(r4_after["received_amount"]) == 50.0
    assert r3_after["status"] == "OPEN"
    assert float(r3_after["received_amount"]) == 0.0


# ================================================================== 应付/付款/核销
def test_finance_payable_payment_settlement(client, auth, demo, seed_vendor_id):
    ap = auth("ap")
    p0 = demo["project_ids"][0]
    vendor_id = seed_vendor_id

    _err(
        client.post(
            "/api/v1/finance/payables",
            json={"vendor_id": 99999999, "amount": "100"},
            headers=ap,
        ),
        422,
        "供应商不存在",
        3000,
    )
    for bad_amount in ("0", "-5"):
        _err(
            client.post(
                "/api/v1/finance/payables",
                json={"vendor_id": vendor_id, "amount": bad_amount},
                headers=ap,
            ),
            422,
            "应付金额必须大于 0",
            3000,
        )
    payable = _ok(
        client.post(
            "/api/v1/finance/payables",
            json={
                "project_id": p0,
                "vendor_id": vendor_id,
                "amount": "500",
                "due_date": "2026-12-31",
                "remark": "测试应付单",
            },
            headers=ap,
        )
    )
    assert payable["status"] == "OPEN"
    listed = _ok(
        client.get(
            "/api/v1/finance/payables",
            params={"vendor_id": vendor_id, "page": 1, "page_size": 100},
            headers=ap,
        )
    )
    row = next(item for item in listed["items"] if item["id"] == payable["id"])
    assert row["vendor_name"] == "华建劳务有限公司"
    assert float(row["open_amount"]) == 500.0
    assert "project_name" in row and "contract_no" in row
    detail = _ok(client.get(f"/api/v1/finance/payables/{payable['id']}", headers=ap))
    assert detail["vendor_name"] == "华建劳务有限公司"
    assert float(detail["open_amount"]) == 500.0

    # 付款校验
    _err(
        client.post(
            "/api/v1/finance/payments",
            json={"project_id": p0, "amount": "100"},
            headers=ap,
        ),
        422,
        "请选择供应商或关联报销单",
        3000,
    )
    _err(
        client.post(
            "/api/v1/finance/payments",
            json={"project_id": p0, "vendor_id": vendor_id, "amount": "0"},
            headers=ap,
        ),
        422,
        "付款金额必须大于 0",
        3000,
    )
    _err(
        client.post(
            "/api/v1/finance/payments",
            json={
                "project_id": p0,
                "vendor_id": vendor_id,
                "payable_id": payable["id"],
                "amount": "600",
                "pay_date": "2026-12-10",
            },
            headers=ap,
        ),
        422,
        "付款金额超过应付未付余额，超付需先审批或调整付款金额",
        3000,
    )

    payment = _ok(
        client.post(
            "/api/v1/finance/payments",
            json={
                "project_id": p0,
                "vendor_id": vendor_id,
                "payable_id": payable["id"],
                "amount": "300",
                "pay_date": "2026-12-10",
                "remark": "测试付款",
            },
            headers=ap,
        )
    )
    assert payment["status"] == "PENDING"
    payable_before_pay = _ok(client.get(f"/api/v1/finance/payables/{payable['id']}", headers=ap))
    assert float(payable_before_pay["paid_amount"]) == 0.0
    paid = _ok(
        client.post(
            f"/api/v1/finance/payments/{payment['id']}/pay",
            json={"pay_date": "2026-12-10"},
            headers=ap,
        )
    )
    assert paid["status"] == "PAID"
    payable_after = _ok(client.get(f"/api/v1/finance/payables/{payable['id']}", headers=ap))
    assert float(payable_after["paid_amount"]) == 300.0
    assert float(payable_after["open_amount"]) == 200.0
    assert payable_after["status"] == "PARTIAL"
    settlements = _ok(
        client.get(
            "/api/v1/finance/settlements",
            params={"biz_type": "PAYMENT", "source_id": payment["id"], "page": 1, "page_size": 50},
            headers=ap,
        )
    )
    assert len(settlements["items"]) == 1
    settle = settlements["items"][0]
    assert settle["target_id"] == payable["id"]
    assert float(settle["amount"]) == 300.0
    assert settle["operator_name"]


# ================================================================== 扩展报表与导出
def test_v11_reports_catalog_data_and_export(client, auth):
    finance = auth("finance")
    ar = auth("ar")
    auditor = _fresh_auditor_headers()
    employee = auth("employee")

    catalog = _ok(client.get("/api/v1/reports/catalog", headers=finance))
    codes = {item["code"] for item in catalog}
    for code in (
        "CUSTOMER_REVENUE",
        "RECEIVABLE_AGING",
        "CONTRACT_EXEC",
        "CUSTOMER_CONCENTRATION",
        "SALES_FUNNEL",
    ):
        assert code in codes
        assert any(item["code"] == code and item["name"] for item in catalog)

    # 客户营收分析：按客户/行业/等级/期间
    for group_by in ("customer", "industry", "level", "period"):
        revenue = _ok(
            client.get(
                "/api/v1/reports/CUSTOMER_REVENUE",
                params={"start": "2026-01", "end": "2026-12", "group_by": group_by},
                headers=finance,
            )
        )
        for key in (
            "total_contract_amount",
            "total_revenue",
            "total_receipt",
            "total_cost",
            "total_gross_profit",
            "gross_margin",
            "items",
        ):
            assert key in revenue
        assert isinstance(revenue["items"], list)

    aging = _ok(
        client.get(
            "/api/v1/reports/RECEIVABLE_AGING",
            params={"start": "2026-01", "end": "2026-12"},
            headers=finance,
        )
    )
    for key in ("total_balance", "total_overdue", "overdue_rate", "customer_count", "buckets", "items"):
        assert key in aging
    assert len(aging["buckets"]) == 5
    assert float(aging["total_balance"]) > 0
    assert isinstance(aging["items"], list)
    assert aging["customer_count"] >= 1

    contract_exec = _ok(
        client.get(
            "/api/v1/reports/CONTRACT_EXEC",
            params={"start": "2026-01", "end": "2026-12", "group_by": "category"},
            headers=finance,
        )
    )
    for key in (
        "total_contracts",
        "total_amount",
        "total_executed",
        "exec_rate",
        "overdue_plan_count",
        "expiring_count",
        "categories",
        "contracts",
        "items",
    ):
        assert key in contract_exec
    assert contract_exec["total_contracts"] >= 1
    detail_exec = _ok(
        client.get(
            "/api/v1/reports/CONTRACT_EXEC",
            params={"start": "2026-01", "end": "2026-12", "group_by": "contract"},
            headers=finance,
        )
    )
    assert "items" in detail_exec

    concentration = _ok(
        client.get(
            "/api/v1/reports/CUSTOMER_CONCENTRATION",
            params={"start": "2026-01", "end": "2026-12"},
            headers=finance,
        )
    )
    for key in (
        "source",
        "total_revenue",
        "customer_count",
        "top1_ratio",
        "cr5",
        "cr10",
        "warning",
        "items",
    ):
        assert key in concentration
    assert isinstance(concentration["items"], list)

    funnel = _ok(
        client.get(
            "/api/v1/reports/SALES_FUNNEL",
            params={"start": "2026-01", "end": "2026-12"},
            headers=finance,
        )
    )
    for key in (
        "lead_count",
        "opportunity_count",
        "opportunity_amount",
        "won_count",
        "won_amount",
        "win_rate",
        "conversion_rate",
        "avg_cycle_days",
        "items",
    ):
        assert key in funnel
    funnel_by_owner = _ok(
        client.get(
            "/api/v1/reports/SALES_FUNNEL",
            params={"start": "2026-01", "end": "2026-12", "group_by": "owner"},
            headers=finance,
        )
    )
    assert "items" in funnel_by_owner

    # 导出 Excel / PDF 并写审计
    excel = client.get(
        "/api/v1/reports/CUSTOMER_REVENUE/export",
        params={"format": "excel", "start": "2026-01", "end": "2026-12"},
        headers=finance,
    )
    assert excel.status_code == 200, excel.text
    assert excel.content[:2] == b"PK"
    pdf = client.get(
        "/api/v1/reports/RECEIVABLE_AGING/export",
        params={"format": "pdf", "start": "2026-01", "end": "2026-12"},
        headers=auditor,
    )
    assert pdf.status_code == 200, pdf.text
    assert pdf.content[:4] == b"%PDF"
    export_logs = _audit_logs(client, finance, target_type="REPORT", action="EXPORT_REPORT")
    assert any(
        (entry.get("after_json") or {}).get("code") == "CUSTOMER_REVENUE"
        and (entry.get("after_json") or {}).get("format") == "excel"
        for entry in export_logs
    )
    assert any(
        (entry.get("after_json") or {}).get("code") == "RECEIVABLE_AGING"
        and (entry.get("after_json") or {}).get("format") == "pdf"
        for entry in export_logs
    )

    # 权限边界
    _err(
        client.get(
            "/api/v1/reports/CUSTOMER_REVENUE/export",
            params={"format": "excel"},
            headers=ar,
        ),
        403,
        "无权",
        1003,
    )
    assert client.get("/api/v1/reports/CUSTOMER_REVENUE", headers=ar).status_code == 200
    _err(client.get("/api/v1/reports/catalog", headers=employee), 403, "无权", 1003)
    _err(
        client.get(
            "/api/v1/reports/RECEIVABLE_AGING/export",
            params={"format": "excel"},
            headers=employee,
        ),
        403,
        "无权",
        1003,
    )


# ================================================================== V1.6.1 回归：下拉选项与不含税金额
def test_meta_options_include_pending_vendor_and_contract_excl_tax(client, auth):
    purchase_h = auth("purchase")
    contract_h = auth("contract")

    # 新建未提交准入的供应商（默认 PENDING）应出现在下拉选项，且黑名单不出现在选项中
    suffix = _uid()
    pending = _ok(
        client.post(
            "/api/v1/vendors",
            json={
                "name": f"待准入供应商-{suffix}",
                "type": "SERVICE",
                "tax_no": f"91310000{suffix.upper()}",
                "submit": False,
            },
            headers=purchase_h,
        )
    )
    assert pending["status"] == "PENDING"

    options = _ok(client.get("/api/v1/meta/options", headers=contract_h))
    vendors = {item["id"]: item for item in options["vendors"]}
    assert pending["id"] in vendors
    assert vendors[pending["id"]]["status"] == "PENDING"
    assert all(item["status"] != "BLACKLIST" for item in options["vendors"])

    # 待准入供应商可作为采购合同相对方，不含税金额与税率随合同落库
    created = _ok(
        client.post(
            "/api/v1/contracts",
            json={
                "name": f"待准入供应商采购合同-{suffix}",
                "category": "PURCHASE",
                "vendor_id": pending["id"],
                "amount": "11300",
                "tax_rate": "0.13",
                "amount_excl_tax": "10000",
                "start_date": "2026-12-01",
                "end_date": "2027-12-01",
            },
            headers=contract_h,
        )
    )
    detail = _ok(client.get(f"/api/v1/contracts/{created['id']}", headers=contract_h))
    assert detail["vendor_id"] == pending["id"]
    assert float(detail["amount"]) == 11300.0
    assert float(detail["amount_excl_tax"]) == 10000.0
    assert float(detail["tax_rate"]) == 0.13


# ================================================================== V1.7.0 合同已作废状态
def test_contract_canceled_status_is_terminal(client, auth, demo):
    contract_h = auth("contract")
    start_date = (date.today() - timedelta(days=10)).isoformat()
    end_date = (date.today() + timedelta(days=20)).isoformat()
    created = _ok(
        client.post(
            "/api/v1/contracts",
            json={
                "name": f"作废合同-{_uid()}",
                "category": "OTHER",
                "project_id": demo["project_ids"][0],
                "amount": "1000",
                "start_date": start_date,
                "end_date": end_date,
            },
            headers=contract_h,
        )
    )
    assert created["status"] == "DRAFT"

    _err(
        client.post(
            f"/api/v1/contracts/{created['id']}/status",
            json={"status": "CANCELED"},
            headers=contract_h,
        ),
        422,
        "作废合同必须填写原因",
        3000,
    )
    canceled = _ok(
        client.post(
            f"/api/v1/contracts/{created['id']}/status",
            json={"status": "CANCELED", "reason": "项目取消，合同作废"},
            headers=contract_h,
        )
    )
    assert canceled["status"] == "CANCELED"

    meta = _ok(client.get("/api/v1/meta/enums", headers=contract_h))
    statuses = {item["value"] for item in meta["enums"]["contract_status"]}
    assert "CANCELED" in statuses
    assert meta["labels"]["CANCELED"]

    _err(
        client.post(
            f"/api/v1/contracts/{created['id']}/status",
            json={"status": "ACTIVE", "reason": "尝试恢复"},
            headers=contract_h,
        ),
        422,
        "已作废合同不能变更状态",
        3000,
    )
    _err(
        client.put(
            f"/api/v1/contracts/{created['id']}",
            json={"name": created["name"], "remark": "终态修改"},
            headers=contract_h,
        ),
        422,
        "已作废合同不能修改",
        3000,
    )
    _err(
        client.post(
            f"/api/v1/contracts/{created['id']}/seal",
            json={"seal_status": "SEALED"},
            headers=contract_h,
        ),
        422,
        "已作废合同不能办理用印",
        3000,
    )
    _err(
        client.post(f"/api/v1/contracts/{created['id']}/activate", headers=contract_h),
        422,
        "已作废合同不能激活",
        3000,
    )
    _err(
        client.post(
            f"/api/v1/contracts/{created['id']}/attachments",
            json={"type": "正本", "file_id": 1, "version": 1},
            headers=contract_h,
        ),
        422,
        "已作废合同不能新增附件",
        3000,
    )
    _err(
        client.post(
            f"/api/v1/contracts/{created['id']}/projects",
            json={"project_id": demo["project_ids"][0], "amount_allocated": "100"},
            headers=contract_h,
        ),
        422,
        "已作废合同不能新增项目分摊",
        3000,
    )
    risks = _ok(client.get("/api/v1/contracts/risks", headers=contract_h))
    assert all(item.get("contract_id") != created["id"] for item in risks)
