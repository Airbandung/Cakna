"""Pydantic response schemas for the Cakna FastAPI backend."""

from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str
    pid: int


class DashboardResponse(BaseModel):
    total_listings: int
    tech_jobs: int
    state_counts: Dict[str, int]
    unlocated_jobs: int
    top_skills: List[Tuple[str, int]]
    role_counts: List[Tuple[str, int]]
    tech_role_names: List[str]


class FilterOptionsResponse(BaseModel):
    states: List[str]
    roles: List[str]
    skills: List[str]
    work_arrangements: List[str]
    employment_types: List[str]
    education_values: List[str]
    languages: List[str]
    sources: List[str]


class JobsResponse(BaseModel):
    total: int
    listings: List[Dict[str, Any]]


class JobDetailResponse(BaseModel):
    job_id: int
    title: str
    url: Optional[str] = None
    company: Optional[str] = None
    state: Optional[str] = None
    city: Optional[str] = None
    role: Optional[str] = None
    salary_min: Optional[float] = None
    salary_max: Optional[float] = None
    salary_currency: Optional[str] = None
    salary_period: Optional[str] = None
    employment_type: Optional[str] = None
    work_arrangement: Optional[str] = None
    posted_at: Optional[datetime | str] = None
    description: Optional[str] = None
    skill_names: List[str] = []
    education_values: List[str] = []
    education_statuses: List[str] = []
    required_experience_years: Optional[Any] = None
    original_description: Optional[str] = None
    benefit_names: List[str] = []
    source: Optional[str] = None
    freshness_category: Optional[str] = None
    listing_status: Optional[str] = None
    last_confirmed_at: Optional[str] = None


class StatisticsResponse(BaseModel):
    role_counts: List[Tuple[str, int]]
    skill_counts: List[Tuple[str, int]]
    requirement_counts: List[Tuple[str, str, int, int, int]]
    job_type_counts: List[Tuple[str, int]]
    posting_trend: List[Tuple[date | datetime | str, Optional[int]]]
    work_arrangement_counts: List[Tuple[str, int]] = []
    benefit_counts: List[Tuple[str, int]] = []


class InsightsResponse(BaseModel):
    salary_by_role: List[Dict[str, Any]]
    salary_by_state: List[Dict[str, Any]]
    salary_by_experience: List[Dict[str, Any]]
    salary_by_work_arrangement: List[Dict[str, Any]]
    work_arrangement_counts: List[Tuple[str, int]]
    benefit_counts: List[Tuple[str, int]]
    top_skills_for_role: List[Tuple[str, int]]
    skill_cooccurrence: List[Dict[str, Any]]
    skill_salary_premium: List[Dict[str, Any]]
    skill_trends: Dict[str, Any]


class MatchResponse(BaseModel):
    total: int
    input_skills: List[str]
    matches: List[Dict[str, Any]]
    top_missing_skills: List[Dict[str, Any]]
