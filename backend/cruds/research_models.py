"""Versioned research publications; source artifacts remain immutable on disk."""
from datetime import datetime
from sqlalchemy import Column, String, Integer, TIMESTAMP, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from cruds.db import Base


class PatentResearchResult(Base):
    __tablename__ = 'patent_research_results'
    result_id = Column(String, primary_key=True)
    request_id = Column(String, nullable=False, index=True)
    conversation_id = Column(String, nullable=True, index=True)
    workspace_id = Column(String, nullable=True, index=True)
    owner_id = Column(String, nullable=True, index=True)
    patent = Column(String, nullable=False, index=True)
    revision = Column(String, nullable=False)
    schema_version = Column(String, nullable=False)
    status = Column(String, nullable=False)
    model = Column(String, nullable=True)
    result_json = Column(JSONB, nullable=False)
    artifact_path = Column(String, nullable=False)
    created_at = Column(TIMESTAMP, nullable=False, default=datetime.now)
    __table_args__ = (UniqueConstraint('request_id', 'revision', name='uq_patent_result_revision'),)


class PatentResearchCandidate(Base):
    __tablename__ = 'patent_research_candidates'
    record_id = Column(String, primary_key=True)
    result_id = Column(String, ForeignKey('patent_research_results.result_id'), nullable=False, index=True)
    candidate_id = Column(String, nullable=False)
    rank = Column(Integer, nullable=False)
    company = Column(String, nullable=False)
    product = Column(String, nullable=False)
    product_url = Column(String, nullable=True)
    candidate_json = Column(JSONB, nullable=False)
    __table_args__ = (
        UniqueConstraint('result_id', 'candidate_id', name='uq_patent_candidate_identity'),
        UniqueConstraint('result_id', 'rank', name='uq_patent_candidate_rank'),
    )
