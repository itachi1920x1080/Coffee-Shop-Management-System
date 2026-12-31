from pydantic import BaseModel, Field
from typing import Optional

class TableBase(BaseModel):
    number: str
    capacity: int
    floor: str = "Ground Floor"
    # Regex pattern ធានាថាស្ថានភាព (status) គឺពិតជាពាក្យមួយក្នុងចំណោមពាក្យទាំងនេះ
    status: Optional[str] = Field(default="Available", pattern="^(Available|Occupied|Reserved|Maintenance)$")

class TableCreate(TableBase):
    pass

class TableUpdate(BaseModel):
    number: Optional[str] = None
    capacity: Optional[int] = None
    floor: Optional[str] = None
    status: Optional[str] = Field(default=None, pattern="^(Available|Occupied|Reserved|Maintenance)$")

class TableResponse(TableBase):
    id: int

    class Config:
        from_attributes = True