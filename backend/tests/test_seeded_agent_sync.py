from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from pydantic import BaseModel, Field
from pydantic.errors import PydanticInvalidForJsonSchema
from sqlalchemy.exc import IntegrityError
from sqlalchemy.sql import operators
from sqlalchemy.sql.elements import BinaryExpression, BooleanClauseList, Grouping

from cruds.db import (
    AgentDefinition,
    AgentRuntimeKind,
    AgentToolAssignment,
    ToolCatalog,
    ToolCatalogType,
)
from services import agents as agents_service


def _write_seed_file(path: Path, *, description: str, prompt: str) -> None:
    path.write_text(
        "\n".join(
            [
                "+++",
                'agent_id = "bug_report_agent"',
                'name = "Bug Report Agent"',
                'slug = "bug-report-agent"',
                f'description = "{description}"',
                'runtime_kind = "direct"',
                'request_model_key = "conversation"',
                'message_name = "bug_report_agent"',
                'structured_response_key = ""',
                'structured_response_source_key = ""',
                'structured_response_default = ""',
                "allow_background_run = false",
                "show_in_supervisor = true",
                "is_active = true",
                "is_public = false",
                'tool_ids = ["ask_user_input", "mcp_clickup"]',
                "",
                "[meta]",
                "seeded = true",
                'include_knowledge_search = true',
                "+++",
                "",
                prompt,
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
        if expression.operator is operators.is_:
            right_name = type(expression.right).__name__
            if right_name == "True_":
                expected = True
            elif right_name == "False_":
                expected = False
            else:
                expected = getattr(expression.right, "value", None)
            return getattr(item, column_name) == expected
        expected = getattr(expression.right, "value", None)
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

    def _source_items(self):
        if self.model is AgentDefinition:
            return list(self.session.agents.values())
        if self.model is AgentToolAssignment:
            return list(self.session.assignments)
        if self.model is ToolCatalog:
            return list(self.session.tool_catalog.values())
        raise AssertionError(f"Unsupported model: {self.model!r}")


class FakeSession:
    def __init__(
        self,
        *,
        agents: list[AgentDefinition] | None = None,
        assignments: list[AgentToolAssignment] | None = None,
        tool_catalog: list[ToolCatalog] | None = None,
    ) -> None:
        self.agents = {agent.agent_id: agent for agent in agents or []}
        self.assignments = list(assignments or [])
        self.tool_catalog = {tool.tool_id: tool for tool in tool_catalog or []}
        self.next_assignment_id = 1
        for index, row in enumerate(self.assignments, start=1):
            row.id = index
            self.next_assignment_id = index + 1
        self.commits = 0

    def query(self, model):
        return FakeQuery(self, model)

    def add(self, obj):
        if isinstance(obj, AgentDefinition):
            self.agents[obj.agent_id] = obj
            return
        if isinstance(obj, AgentToolAssignment):
            if getattr(obj, "id", None) is None:
                obj.id = self.next_assignment_id
                self.next_assignment_id += 1
            self.assignments.append(obj)
            return
        if isinstance(obj, ToolCatalog):
            self.tool_catalog[obj.tool_id] = obj
            return
        raise AssertionError(f"Unsupported add object: {obj!r}")

    def delete(self, obj):
        if isinstance(obj, AgentToolAssignment):
            self.assignments = [row for row in self.assignments if row is not obj]
            return
        if isinstance(obj, AgentDefinition):
            self.agents.pop(obj.agent_id, None)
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

    @contextmanager
    def begin_nested(self):
        yield

    def close(self):
        return None


def test_load_seeded_agents_reads_seed_files(monkeypatch, tmp_path):
    seed_path = tmp_path / "bug_report_agent.md"
    monkeypatch.setattr(agents_service, "_SEEDED_AGENT_TEMPLATE_DIR", tmp_path)
    _write_seed_file(
        seed_path,
        description="Read directly from seed path",
        prompt="# Prompt from seed file",
    )

    loaded = agents_service.load_seeded_agents()

    assert len(loaded) == 1
    assert loaded[0].agent_id == "bug_report_agent"
    assert loaded[0].description == "Read directly from seed path"
    assert loaded[0].prompt == "# Prompt from seed file\n"


def test_browser_agent_seed_includes_auth_retry_and_error_status_guidance():
    template = agents_service.get_seeded_agent_template("browser_agent")

    assert template is not None
    assert (
        "session remained on an auth-method or login page"
        in template.prompt
    )
    assert (
        "Do not use `unknown` for a normal success case."
        in template.prompt
    )

def test_ensure_seeded_agents_reconciles_existing_agent(monkeypatch, tmp_path):
    seed_path = tmp_path / "bug_report_agent.md"
    _write_seed_file(
        seed_path,
        description="Fresh description from seed",
        prompt="# Fresh prompt",
    )
    monkeypatch.setattr(agents_service, "_SEEDED_AGENT_TEMPLATE_DIR", tmp_path)
    monkeypatch.setattr(agents_service, "refresh_agent_definition_cache", lambda *_: None)

    stale_agent = AgentDefinition(
        agent_id="bug_report_agent",
        name="Old Agent",
        slug="old-agent",
        description="Stale description",
        prompt="# Stale prompt",
        runtime_kind=AgentRuntimeKind.DIRECT,
        request_model_key="conversation",
        message_name="bug_report_agent",
        allow_background_run=True,
        show_in_supervisor=False,
        created_by="user",
        is_active=False,
        is_public=True,
        meta={"seeded": True, "old": True},
    )
    stale_assignment = AgentToolAssignment(
        agent_id="bug_report_agent",
        tool_id="old_tool",
        meta={"seeded": False},
    )
    tool_catalog = [
        ToolCatalog(
            tool_id="ask_user_input",
            name="ask_user_input",
            description="",
            tool_type=ToolCatalogType.LOCAL,
            is_active=True,
            meta={},
        ),
        ToolCatalog(
            tool_id="mcp_clickup",
            name="clickup",
            description="",
            tool_type=ToolCatalogType.MCP,
            source_key="clickup",
            is_active=True,
            meta={},
        ),
    ]
    db = FakeSession(
        agents=[stale_agent],
        assignments=[stale_assignment],
        tool_catalog=tool_catalog,
    )

    result = agents_service.ensure_seeded_agents(db=db)

    assert result["updated"] == 1
    refreshed = db.agents["bug_report_agent"]
    assert refreshed.name == "Bug Report Agent"
    assert refreshed.description == "Fresh description from seed"
    assert refreshed.prompt == "# Fresh prompt\n"
    assert refreshed.is_active is True
    assert refreshed.is_public is False
    assert refreshed.created_by == "system"
    assert {row.tool_id for row in db.assignments} == {"ask_user_input", "mcp_clickup"}


def test_ensure_seeded_agents_recovers_from_concurrent_insert(monkeypatch, tmp_path):
    seed_path = tmp_path / "bug_report_agent.md"
    _write_seed_file(
        seed_path,
        description="Fresh description from seed",
        prompt="# Fresh prompt",
    )
    monkeypatch.setattr(agents_service, "_SEEDED_AGENT_TEMPLATE_DIR", tmp_path)
    monkeypatch.setattr(agents_service, "refresh_agent_definition_cache", lambda *_: None)

    tool_catalog = [
        ToolCatalog(
            tool_id="ask_user_input",
            name="ask_user_input",
            description="",
            tool_type=ToolCatalogType.LOCAL,
            is_active=True,
            meta={},
        ),
        ToolCatalog(
            tool_id="mcp_clickup",
            name="clickup",
            description="",
            tool_type=ToolCatalogType.MCP,
            source_key="clickup",
            is_active=True,
            meta={},
        ),
    ]

    class ConcurrentInsertSession(FakeSession):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.pending_agent: AgentDefinition | None = None
            self.flush_attempts = 0

        def add(self, obj):
            if isinstance(obj, AgentDefinition) and obj.agent_id not in self.agents:
                self.pending_agent = obj
                return
            super().add(obj)

        def flush(self):
            if self.pending_agent is None:
                return super().flush()
            self.flush_attempts += 1
            if self.flush_attempts == 1:
                self.agents[self.pending_agent.agent_id] = AgentDefinition(
                    agent_id="bug_report_agent",
                    name="Concurrent Agent",
                    slug="bug-report-agent",
                    description="Concurrent description",
                    prompt="# Concurrent prompt",
                    runtime_kind=AgentRuntimeKind.DIRECT,
                    request_model_key="conversation",
                    message_name="bug_report_agent",
                    allow_background_run=False,
                    show_in_supervisor=True,
                    created_by="user",
                    is_active=False,
                    is_public=True,
                    meta={"seeded": True, "from_race": True},
                )
                self.pending_agent = None
                raise IntegrityError("insert into agents", {}, Exception("duplicate key"))
            self.agents[self.pending_agent.agent_id] = self.pending_agent
            self.pending_agent = None
            return None

    db = ConcurrentInsertSession(tool_catalog=tool_catalog)

    result = agents_service.ensure_seeded_agents(db=db)

    assert result["created"] == 0
    assert result["updated"] == 1
    refreshed = db.agents["bug_report_agent"]
    assert refreshed.name == "Bug Report Agent"
    assert refreshed.description == "Fresh description from seed"
    assert refreshed.prompt == "# Fresh prompt\n"
    assert refreshed.created_by == "system"
    assert refreshed.is_active is True
    assert refreshed.is_public is False
    assert {row.tool_id for row in db.assignments} == {"ask_user_input", "mcp_clickup"}


def test_sync_tool_catalog_recovers_from_concurrent_insert(monkeypatch):
    spec = agents_service._CodeToolSpec(
        "display_3d",
        "Display 3D",
        "Render model artifacts",
        "local",
    )
    monkeypatch.setattr(agents_service, "_code_tool_specs", lambda: (spec,))
    monkeypatch.setattr(agents_service, "_build_tool_catalog_meta", lambda _spec: {})

    class ConcurrentToolInsertSession(FakeSession):
        def __init__(self):
            super().__init__()
            self.pending_tool: ToolCatalog | None = None
            self.flush_attempts = 0

        def add(self, obj):
            if isinstance(obj, ToolCatalog) and obj.tool_id not in self.tool_catalog:
                self.pending_tool = obj
                return
            super().add(obj)

        def flush(self):
            if self.pending_tool is None:
                return super().flush()
            self.flush_attempts += 1
            if self.flush_attempts == 1:
                self.tool_catalog[self.pending_tool.tool_id] = ToolCatalog(
                    tool_id=self.pending_tool.tool_id,
                    name="Concurrent display tool",
                    description="Stale description",
                    tool_type=ToolCatalogType.LOCAL,
                    is_active=False,
                    meta={"stale": True},
                )
                self.pending_tool = None
                raise IntegrityError(
                    "insert into tool_catalog", {}, Exception("duplicate key")
                )
            raise AssertionError("Unexpected second insert")

    db = ConcurrentToolInsertSession()

    result = agents_service.sync_code_tool_catalog(db)

    assert result == {"created": 0, "updated": 1}
    row = db.tool_catalog["display_3d"]
    assert row.name == "Display 3D"
    assert row.description == "Render model artifacts"
    assert row.is_active is True
    assert row.meta == {}


def test_sync_seeded_agent_source_writes_admin_edits_back_to_file(monkeypatch, tmp_path):
    seed_path = tmp_path / "bug_report_agent.md"
    _write_seed_file(
        seed_path,
        description="Original description",
        prompt="# Original prompt",
    )
    monkeypatch.setattr(agents_service, "_SEEDED_AGENT_TEMPLATE_DIR", tmp_path)

    agent = AgentDefinition(
        agent_id="bug_report_agent",
        name="Bug Report Agent Edited",
        slug="bug-report-agent-edited",
        description="Edited description",
        prompt="# Edited prompt",
        runtime_kind=AgentRuntimeKind.DIRECT,
        request_model_key="conversation",
        message_name="bug_report_agent",
        allow_background_run=True,
        show_in_supervisor=False,
        created_by="system",
        is_active=False,
        is_public=True,
        meta={"seeded": True, "seed_file": "bug_report_agent.md", "custom_flag": "kept"},
    )
    assignments = [
        AgentToolAssignment(agent_id="bug_report_agent", tool_id="ask_user_input", meta={"source": "admin"}),
        AgentToolAssignment(agent_id="bug_report_agent", tool_id="mcp_clickup", meta={"source": "admin"}),
    ]
    tool_catalog = [
        ToolCatalog(
            tool_id="ask_user_input",
            name="ask_user_input",
            description="",
            tool_type=ToolCatalogType.LOCAL,
            is_active=True,
            meta={},
        ),
        ToolCatalog(
            tool_id="mcp_clickup",
            name="clickup",
            description="",
            tool_type=ToolCatalogType.MCP,
            source_key="clickup",
            is_active=True,
            meta={},
        ),
    ]
    db = FakeSession(agents=[agent], assignments=assignments, tool_catalog=tool_catalog)

    assert agents_service.sync_seeded_agent_source_from_db(db, agent) is True

    reloaded = agents_service.get_seeded_agent_template("bug_report_agent")
    assert reloaded is not None
    assert reloaded.name == "Bug Report Agent Edited"
    assert reloaded.slug == "bug-report-agent-edited"
    assert reloaded.description == "Edited description"
    assert reloaded.prompt == "# Edited prompt\n"
    assert reloaded.tool_ids == ("ask_user_input", "mcp_clickup")
    assert reloaded.meta["custom_flag"] == "kept"


def test_build_tool_catalog_meta_infers_local_tool_schemas(monkeypatch):
    class DemoToolInput(BaseModel):
        query: str = Field(..., description="Search query")

    def demo_tool_impl(query: str) -> dict[str, str]:
        return {"result": query}

    class DemoTool:
        args_schema = DemoToolInput
        func = staticmethod(demo_tool_impl)

    monkeypatch.setattr(
        agents_service,
        "_local_tool_resolver_map",
        lambda: {"demo_tool": lambda: DemoTool()},
    )
    agents_service._tool_contract_cache.clear()

    meta = agents_service._build_tool_catalog_meta(
        agents_service._CodeToolSpec(
            "demo_tool",
            "Demo Tool",
            "Demo description",
            "local",
        )
    )

    assert meta["schema_source"] == "args_schema+return_annotation"
    assert meta["input_schema"]["properties"]["query"]["type"] == "string"
    assert meta["output_schema"]["type"] == "object"
    assert meta["output_schema"]["additionalProperties"]["type"] == "string"


def test_build_tool_catalog_meta_skips_unexportable_args_schema(monkeypatch):
    class BadSchema:
        @staticmethod
        def model_json_schema():
            raise PydanticInvalidForJsonSchema("callable schema")

    def demo_tool_impl() -> str:
        return "ok"

    class DemoTool:
        args_schema = BadSchema
        func = staticmethod(demo_tool_impl)
        args = {"fallback_field": {"type": "string"}}

    monkeypatch.setattr(
        agents_service,
        "_local_tool_resolver_map",
        lambda: {"bad_schema_tool": lambda: DemoTool()},
    )
    agents_service._tool_contract_cache.clear()

    meta = agents_service._build_tool_catalog_meta(
        agents_service._CodeToolSpec(
            "bad_schema_tool",
            "Bad Schema Tool",
            "Demo description",
            "local",
        )
    )

    assert meta["schema_source"] == "tool_args+return_annotation"
    assert meta["input_schema"]["properties"]["fallback_field"]["type"] == "string"
    assert meta["output_schema"]["type"] == "string"


def test_mark_agent_definition_cache_dirty_touches_agent_timestamp():
    agent = AgentDefinition(
        agent_id="demo_agent",
        name="Demo Agent",
        slug="demo-agent",
        description="Demo description",
        prompt="# Demo prompt",
        runtime_kind=AgentRuntimeKind.DIRECT,
        request_model_key="conversation",
        message_name="demo_agent",
        allow_background_run=False,
        show_in_supervisor=True,
        created_by="user",
        is_active=True,
        is_public=False,
        meta={},
    )
    previous_updated_at = datetime.now() - timedelta(minutes=5)
    agent.updated_at = previous_updated_at
    db = FakeSession(agents=[agent])

    agents_service.mark_agent_definition_cache_dirty(db, agent=agent)

    assert agent.updated_at is not None
    assert agent.updated_at > previous_updated_at


def test_runtime_lookup_refreshes_when_agent_cache_state_changes(monkeypatch):
    initial_tool = ToolCatalog(
        tool_id="ask_user_input",
        name="ask_user_input",
        description="Ask user for input",
        tool_type=ToolCatalogType.LOCAL,
        is_active=True,
        meta={},
    )
    updated_tool = ToolCatalog(
        tool_id="bash_tool",
        name="bash_tool",
        description="Run shell commands",
        tool_type=ToolCatalogType.LOCAL,
        is_active=True,
        meta={},
    )

    initial_agent = AgentDefinition(
        agent_id="demo_agent",
        name="Demo Agent",
        slug="demo-agent",
        description="Initial description",
        prompt="# Initial prompt",
        runtime_kind=AgentRuntimeKind.DIRECT,
        request_model_key="conversation",
        message_name="demo_agent",
        allow_background_run=False,
        show_in_supervisor=True,
        created_by="user",
        is_active=True,
        is_public=False,
        meta={},
    )
    initial_agent.updated_at = datetime.now() - timedelta(minutes=2)
    initial_assignment = AgentToolAssignment(
        agent_id="demo_agent",
        tool_id="ask_user_input",
        meta={"source": "admin"},
    )
    initial_assignment.updated_at = datetime.now() - timedelta(minutes=2)

    refreshed_agent = AgentDefinition(
        agent_id="demo_agent",
        name="Demo Agent",
        slug="demo-agent",
        description="Refreshed description",
        prompt="# Refreshed prompt",
        runtime_kind=AgentRuntimeKind.DIRECT,
        request_model_key="conversation",
        message_name="demo_agent",
        allow_background_run=False,
        show_in_supervisor=True,
        created_by="user",
        is_active=True,
        is_public=False,
        meta={},
    )
    refreshed_agent.updated_at = datetime.now()
    refreshed_assignment = AgentToolAssignment(
        agent_id="demo_agent",
        tool_id="bash_tool",
        meta={"source": "admin"},
    )
    refreshed_assignment.updated_at = datetime.now()

    initial_db = FakeSession(
        agents=[initial_agent],
        assignments=[initial_assignment],
        tool_catalog=[initial_tool, updated_tool],
    )
    refreshed_db = FakeSession(
        agents=[refreshed_agent],
        assignments=[refreshed_assignment],
        tool_catalog=[initial_tool, updated_tool],
    )

    sessions = [initial_db, refreshed_db]

    def fake_session_local():
        if sessions:
            return sessions.pop(0)
        return refreshed_db

    monkeypatch.setattr(agents_service, "SessionLocal", fake_session_local)
    monkeypatch.setattr(agents_service, "_agent_cache", agents_service._EMPTY_CACHE)
    monkeypatch.setattr(agents_service, "_agent_cache_state", agents_service._EMPTY_CACHE_STATE)

    first_definition = agents_service.get_agent_runtime_definition("demo_agent")

    assert first_definition is not None
    assert first_definition.description == "Initial description"

    refreshed_definition = agents_service.get_agent_runtime_definition("demo_agent")
    refreshed_tools = agents_service.get_agent_tool_catalog_entries("demo_agent")

    assert refreshed_definition is not None
    assert refreshed_definition.description == "Refreshed description"
    assert [tool.tool_id for tool in refreshed_tools] == ["bash_tool"]
