"""The print queue: each role's layout and holders, and the jobs a member may print by hand."""

from typing import Self

from pydantic import BaseModel, Field, model_validator

from enums import PaperSize, PrintJobState, PrintRole
from models import PRINTER_NAME_MAX, STATION_LABEL_MAX, STOCK_NAME_MAX
from schemas.common import UtcDateTime


class PrintLayoutIn(BaseModel):
    """What a role prints on: a paper size for a slip, a label stock for anything else.

    **Exactly one of the two**, as `models.PrintRoleLayout` stores it. Which
    one a role takes, and whether the stock exists, are the route's to check.
    """

    paper: PaperSize | None = None
    stock: str | None = Field(default=None, min_length=1, max_length=STOCK_NAME_MAX)

    @model_validator(mode="after")
    def laid_out_on_one_thing(self) -> Self:
        """Neither or both is a 422."""
        if (self.paper is None) == (self.stock is None):
            raise ValueError("A role is laid out on a paper size or a label stock, not both.")
        return self


class RoleHolderOut(BaseModel):
    """One printer holding a role, and the device it is declared on."""

    printer_id: int
    name: str = Field(max_length=PRINTER_NAME_MAX)
    station_id: int
    station: str = Field(max_length=STATION_LABEL_MAX)
    online: bool


class PrintRoleOut(BaseModel):
    """One role as the settings show it: its layout, its holders and how many jobs wait.

    `paper` and `stock` are both null until an admin lays the role out, and a
    role with no layout takes no holder. `waiting` counts jobs with something
    left to print, and `online` how many holders could claim one now.
    """

    role: PrintRole
    paper: PaperSize | None
    stock: str | None
    holders: list[RoleHolderOut]
    waiting: int
    online: int


class PrintJobOut(BaseModel):
    """A job a member may print by hand: its role, when it was queued, and how many items are left.

    Names nobody: what the job prints is the PDF's, rendered at delivery.
    """

    id: int
    role: PrintRole
    state: PrintJobState
    queued_at: UtcDateTime
    items: int
