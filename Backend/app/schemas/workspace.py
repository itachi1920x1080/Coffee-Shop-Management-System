from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


WORKSPACE_STATUSES = "^(Available|Occupied|Reserved|Maintenance)$"


class BuildingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class FloorResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    number: int
    name: str


class WorkspaceRoomResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    capacity: int
    price_per_hour: float
    status: str
    floor: Optional[str] = None
    floor_number: Optional[int] = None


class WorkspaceTableResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    number: str
    capacity: int
    status: str
    floor: Optional[str] = None
    floor_number: Optional[int] = None


class SofaAreaBase(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    floor: str = "Ground Floor"
    capacity: int = Field(default=4, ge=1)
    status: str = Field(default="Available", pattern=WORKSPACE_STATUSES)


class SofaAreaCreate(SofaAreaBase):
    pass


class SofaAreaUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    floor: Optional[str] = None
    capacity: Optional[int] = Field(default=None, ge=1)
    status: Optional[str] = Field(default=None, pattern=WORKSPACE_STATUSES)


class SofaAreaResponse(SofaAreaBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    floor_number: Optional[int] = None


class WorkspaceOverview(BaseModel):
    building: Optional[BuildingResponse] = None
    floors: List[FloorResponse]
    rooms: List[WorkspaceRoomResponse]
    tables: List[WorkspaceTableResponse]
    sofa_areas: List[SofaAreaResponse]
