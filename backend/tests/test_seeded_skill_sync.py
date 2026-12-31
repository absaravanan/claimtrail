from __future__ import annotations

from pathlib import Path

from sqlalchemy.sql import operators
from sqlalchemy.sql.elements import (
    BinaryExpression,
    BooleanClauseList,
    Grouping,
)

from cruds.db import (
    Skill,
    SkillAgentAssignment,
    SkillAssignmentType,
    SkillScopeType,
)
from services import skills as skills_service


def _write_seed_file(path: Path, *, summary: str, content: str) -> None:
    path.write_text(
        "\n".join(
            [
                "+++",
                'skill_id = "seeded_browser_skill"',
                'name = "Seeded Browser Skill"',
                'slug = "seeded-browser-skill"',
                f'summary = "{summary}"',
                'scope_type = "global"',
                'workspace_id = ""',
                'user_id = ""',
                "is_public = false",
                "is_active = true",
                'allowed_agent_ids = ["browser_agent"]',
                'default_agent_ids = ["browser_agent"]',
                "",
                "[meta]",
                "seeded = true",
                'workflow = "browser_task"',
                "+++",
                "",
                content,
                "",
            ]
        ),
        encoding="utf-8",
    )


def _unwrap_expression(expression):
    while isinstance(expression, Grouping):
        expression = expression.element
    return expression


def _matches(item, expression) -> bool:
    expression = _unwrap_expression(expression)
    if isinstance(expression, BooleanClauseList):
        if expression.operator is operators.or_:
            return any(_matches(item, clause) for clause in expression.clauses)
        return all(_matches(item, clause) for clause in expression.clauses)
    if isinstance(expression, BinaryExpression):
        column_name = expression.left.key
        expected = expression.right.value
        if expression.operator is operators.eq:
            return getattr(item, column_name) == expected
    raise AssertionError(f"Unsupported SQL expression: {expression!r}")


class FakeQuery:
    def __init__(self, session: "FakeSession", model):
        self.session = session
        self.model = model
        self.criteria = []

    def filter(self, *criteria):
        self.criteria.extend(criteria)
        return self

    def first(self):
        items = self.all()
        return items[0] if items else None

    def all(self):
        return [
            item
            for item in self._source_items()
            if all(_matches(item, criterion) for criterion in self.criteria)
        ]

    def delete(self, synchronize_session=False):
        del synchronize_session
        items = self.all()
        for item in items:
            self.session.delete(item)
        return len(items)

    def _source_items(self):
        if self.model is Skill:
            return list(self.session.skills.values())
        if self.model is SkillAgentAssignment:
            return list(self.session.assignments)
        raise AssertionError(f"Unsupported model: {self.model!r}")


class FakeSession:
    def __init__(
        self,
        *,
        skills: list[Skill] | None = None,
        assignments: list[SkillAgentAssignment] | None = None,
    ) -> None:
        self.skills = {skill.skill_id: skill for skill in skills or []}
        self.assignments = list(assignments or [])
        self.next_assignment_id = 1
        for index, row in enumerate(self.assignments, start=1):
            row.id = index
            self.next_assignment_id = index + 1
        self.commits = 0

    def query(self, model):
        return FakeQuery(self, model)

    def add(self, obj):
        if isinstance(obj, Skill):
            self.skills[obj.skill_id] = obj
            return
        if isinstance(obj, SkillAgentAssignment):
            if getattr(obj, "id", None) is None:
                obj.id = self.next_assignment_id
                self.next_assignment_id += 1
            self.assignments.append(obj)
            return
        raise AssertionError(f"Unsupported add object: {obj!r}")

    def delete(self, obj):
        if isinstance(obj, SkillAgentAssignment):
            self.assignments = [
                row for row in self.assignments if row is not obj
            ]
            return
        if isinstance(obj, Skill):
            self.skills.pop(obj.skill_id, None)
            return
        raise AssertionError(f"Unsupported delete object: {obj!r}")

    def flush(self):
        return None

    def commit(self):
        self.commits += 1

    def rollback(self):
        return None

    def refresh(self, _obj):
        return None

    def close(self):
        return None


def test_startup_reconcile_overwrites_existing_seeded_skill(
    monkeypatch,
    tmp_path,
):
    seed_path = tmp_path / "seeded_browser_skill.md"
    _write_seed_file(
        seed_path,
        summary="Fresh summary from seed data",
        content="# Fresh upload instructions",
    )
    monkeypatch.setattr(skills_service, "_SEEDED_SKILL_TEMPLATE_DIR", tmp_path)
    monkeypatch.setattr(
        skills_service,
        "refresh_skill_definition_cache",
        lambda *_: None,
    )
    monkeypatch.setattr(skills_service, "sync_skill_record", lambda *_: None)

    stale_skill = Skill(
        skill_id="seeded_browser_skill",
        name="Old Name",
        slug="old-slug",
        summary="Stale summary from db",
        content="# Stale content",
        scope_type=SkillScopeType.GLOBAL,
        workspace_id=None,
        user_id=None,
        created_by="user",
        is_active=False,
        is_public=True,
        meta={"seeded": True, "category": "seeded", "workflow": "old"},
    )
    stale_assignment = SkillAgentAssignment(
        skill_id="seeded_browser_skill",
        agent_id="old_agent",
        assignment_type=SkillAssignmentType.ALLOW,
        meta={"seeded": False},
    )
    db = FakeSession(skills=[stale_skill], assignments=[stale_assignment])

    result = skills_service.ensure_seeded_skills(db=db)

    assert result == {"created": 0, "updated": 1, "assignment_updates": 1}
    refreshed = db.skills["seeded_browser_skill"]
    assert refreshed.name == "Seeded Browser Skill"
    assert refreshed.slug == "seeded-browser-skill"
    assert refreshed.summary == "Fresh summary from seed data"
    assert refreshed.content == "# Fresh upload instructions\n"
    assert refreshed.is_active is True
    assert refreshed.is_public is False
    assert refreshed.created_by == "system"
    assert refreshed.meta["workflow"] == "browser_task"
    assert refreshed.meta["seed_file"] == "seeded_browser_skill.md"
    assert {
        (row.agent_id, row.assignment_type)
        for row in db.assignments
    } == {
        ("browser_agent", SkillAssignmentType.ALLOW),
        ("browser_agent", SkillAssignmentType.DEFAULT_LOAD),
    }

def test_sync_seeded_skill_source_writes_admin_edits_back_to_seed_file(
    monkeypatch,
    tmp_path,
):
    seed_path = tmp_path / "seeded_browser_skill.md"
    _write_seed_file(
        seed_path,
        summary="Original summary",
        content="# Original upload instructions",
    )
    monkeypatch.setattr(skills_service, "_SEEDED_SKILL_TEMPLATE_DIR", tmp_path)

    edited_skill = Skill(
        skill_id="seeded_browser_skill",
        name="Seeded Browser Skill Edited",
        slug="seeded-browser-skill-edited",
        summary="Edited summary from admin",
        content="# Edited upload instructions",
        scope_type=SkillScopeType.GLOBAL,
        workspace_id=None,
        user_id=None,
        created_by="system",
        is_active=False,
        is_public=True,
        meta={
            "seeded": True,
            "workflow": "browser_task",
            "custom_flag": "kept",
            "seed_file": "seeded_browser_skill.md",
        },
    )
    assignments = [
        SkillAgentAssignment(
            skill_id="seeded_browser_skill",
            agent_id="browser_agent",
            assignment_type=SkillAssignmentType.ALLOW,
            meta={"seeded": True},
        ),
        SkillAgentAssignment(
            skill_id="seeded_browser_skill",
            agent_id="supervisor_agent",
            assignment_type=SkillAssignmentType.ALLOW,
            meta={"seeded": False},
        ),
    ]
    db = FakeSession(skills=[edited_skill], assignments=assignments)

    assert (
        skills_service.sync_seeded_skill_source_from_db(db, edited_skill)
        is True
    )

    reloaded_template = skills_service.get_seeded_skill_template(
        "seeded_browser_skill"
    )
    assert reloaded_template is not None
    assert reloaded_template.name == "Seeded Browser Skill Edited"
    assert reloaded_template.slug == "seeded-browser-skill-edited"
    assert reloaded_template.summary == "Edited summary from admin"
    assert reloaded_template.content == "# Edited upload instructions\n"
    assert reloaded_template.is_active is False
    assert reloaded_template.is_public is True
    assert reloaded_template.allowed_agent_ids == (
        "browser_agent",
        "supervisor_agent",
    )
    assert reloaded_template.default_agent_ids == ()
    assert reloaded_template.meta["custom_flag"] == "kept"
    assert "seed_file" not in seed_path.read_text(encoding="utf-8")


def test_sync_seeded_skill_source_creates_seed_file_for_new_admin_skill(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(skills_service, "_SEEDED_SKILL_TEMPLATE_DIR", tmp_path)

    new_skill = Skill(
        skill_id="custom-skill-1234",
        name="Custom Admin Skill",
        slug="custom-admin-skill",
        summary="Created from the admin page",
        content="# Custom instructions",
        scope_type=SkillScopeType.USER,
        workspace_id="ws-123",
        user_id="user-1",
        created_by="user-1",
        is_active=True,
        is_public=False,
        meta={"category": "custom"},
    )
    assignments = [
        SkillAgentAssignment(
            skill_id="custom-skill-1234",
            agent_id="browser_agent",
            assignment_type=SkillAssignmentType.ALLOW,
            meta={"source": "admin"},
        ),
        SkillAgentAssignment(
            skill_id="custom-skill-1234",
            agent_id="browser_agent",
            assignment_type=SkillAssignmentType.DEFAULT_LOAD,
            meta={"source": "admin"},
        ),
    ]
    db = FakeSession(skills=[new_skill], assignments=assignments)

    assert (
        skills_service.sync_seeded_skill_source_from_db(db, new_skill)
        is True
    )

    seed_path = tmp_path / "custom_admin_skill.md"
    assert seed_path.exists()
    reloaded_template = skills_service.get_seeded_skill_template(
        "custom-skill-1234"
    )
    assert reloaded_template is not None
    assert reloaded_template.file_path == seed_path
    assert reloaded_template.summary == "Created from the admin page"
    assert reloaded_template.scope_type == skills_service.SkillScope.USER
    assert reloaded_template.user_id == "user-1"
    assert reloaded_template.allowed_agent_ids == ("browser_agent",)
    assert reloaded_template.default_agent_ids == ("browser_agent",)
    assert reloaded_template.meta["category"] == "custom"
    assert new_skill.meta["seeded"] is True
    assert new_skill.meta["seed_file"] == "custom_admin_skill.md"


def test_sync_seeded_skill_source_defaults_missing_boolean_flags(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(skills_service, "_SEEDED_SKILL_TEMPLATE_DIR", tmp_path)

    new_skill = Skill(
        skill_id="custom-skill-null-bools",
        name="Custom Admin Skill",
        slug="custom-admin-skill",
        summary="Created from the admin page",
        content="# Custom instructions",
        scope_type=SkillScopeType.USER,
        workspace_id="ws-123",
        user_id="user-1",
        created_by="user-1",
        is_active=None,
        is_public=None,
        meta={"category": "custom"},
    )
    db = FakeSession(skills=[new_skill], assignments=[])

    assert (
        skills_service.sync_seeded_skill_source_from_db(db, new_skill)
        is True
    )

    reloaded_template = skills_service.get_seeded_skill_template(
        "custom-skill-null-bools"
    )
    assert reloaded_template is not None
    assert reloaded_template.is_active is True
    assert reloaded_template.is_public is False


def test_load_seeded_skill_templates_skips_malformed_files(
    monkeypatch,
    tmp_path,
):
    valid_seed_path = tmp_path / "seeded_browser_skill.md"
    _write_seed_file(
        valid_seed_path,
        summary="Fresh summary from seed data",
        content="# Fresh upload instructions",
    )
    malformed_seed_path = tmp_path / "broken_skill.md"
    malformed_seed_path.write_text("not-frontmatter\n", encoding="utf-8")
    monkeypatch.setattr(skills_service, "_SEEDED_SKILL_TEMPLATE_DIR", tmp_path)

    templates = skills_service.load_seeded_skill_templates()

    assert [template.skill_id for template in templates] == [
        "seeded_browser_skill"
    ]
