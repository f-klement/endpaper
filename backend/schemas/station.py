"""A joined device, a scanning station or a Lectern: the code an admin shows, and what it becomes."""

from typing import Final, Literal, Self

from pydantic import BaseModel, Field, field_validator, model_validator

from enums import PaperSize, StationKind
from models import PRINTER_NAME_MAX, REPORTED_BROWSER_MAX, STATION_LABEL_MAX, STOCK_NAME_MAX
from schemas.common import RowIdField, UtcDateTime, one_line_without_invisible_characters
from schemas.user import Token

#: Where a station is. `pending` is a code still showing; `enrolled` a station
#: that works; `ended` one a restore ended or whose pass lapsed, which has to be
#: enrolled again.
StationState = Literal["pending", "enrolled", "ended"]

#: How long the secret a code carries is, as `secrets.token_urlsafe(32)` spells
#: it. The redeem body is bounded by it, so a caller cannot ask the server to
#: hash a megabyte.
STATION_SECRET_LENGTH = 43


class StationOpen(BaseModel):
    """An admin asking for a code that joins a device.

    A station acts as `user_id`, which it must name; a Lectern acts as nobody,
    so naming one for it is refused rather than ignored.
    """

    kind: StationKind = StationKind.STATION
    user_id: RowIdField | None = None
    label: str = Field(min_length=1, max_length=STATION_LABEL_MAX)

    @field_validator("label")
    @classmethod
    def tidy(cls, value: str) -> str:
        """One line, and a name that normalises to nothing is refused."""
        return _tidy_label(value)

    @model_validator(mode="after")
    def names_a_member_only_for_a_station(self) -> Self:
        """A station without a member, or a Lectern with one, is a 422."""
        _refuse_a_member_unless_a_station(self.kind, self.user_id)
        return self


def _tidy_label(value: str) -> str:
    """A device's name on one line. One that normalises to nothing is refused,
    for the reason `CollectionCreate.tidy` gives: it is what the admin picks a
    lost phone out of the list by."""
    cleaned = one_line_without_invisible_characters(value)
    if not cleaned:
        raise ValueError("A station needs a name.")
    return cleaned


def _refuse_a_member_unless_a_station(kind: StationKind, user_id: int | None) -> None:
    if (kind is StationKind.STATION) != (user_id is not None):
        raise ValueError("A station names the member it acts as; a Lectern names nobody.")


class PrinterOut(BaseModel):
    """A declared printer as the admin's list shows it."""

    id: int
    name: str
    paper: PaperSize | None
    stock: str | None
    created_at: UtcDateTime


#: The most USB printers one report may name. A desk holds one or two; past
#: this a list is no longer evidence of anything.
REPORTED_USB_PRINTERS_MAX: Final = 8

#: The longest product name a USB printer may report, as a browser's own is.
REPORTED_USB_NAME_MAX: Final = 80


class UsbPrinter(BaseModel):
    """A USB printer a station's browser was granted through WebUSB, by its own word.

    Detected, not declared: the browser read the device's descriptors after an
    admin picked it in the browser's chooser. The ids are the USB vendor and
    product ids, 16 bits each; `name` the product name string the device
    carries, null where it carries none.
    """

    vendor_id: int = Field(ge=0, le=0xFFFF)
    product_id: int = Field(ge=0, le=0xFFFF)
    name: str | None = Field(default=None, max_length=REPORTED_USB_NAME_MAX)

    @field_validator("name")
    @classmethod
    def tidy(cls, value: str | None) -> str | None:
        """`StationReport.tidy`'s rule."""
        if value is None:
            return None
        return one_line_without_invisible_characters(value) or None


class StationOut(BaseModel):
    """One joined device, as the admin's list shows it. Never carries the secret."""

    id: int
    label: str
    kind: StationKind
    state: StationState
    #: The member a station acts as, whose name a Book scanned on it records.
    #: Null for a Lectern, which acts as nobody.
    member: str | None
    #: The admin who showed the code; null once that account is gone.
    enrolled_by: str | None
    created_at: UtcDateTime
    enrolled_at: UtcDateTime | None
    #: When a pending code stops working. Null once redeemed.
    expires_at: UtcDateTime | None
    #: When a joined device's pass ends. Null while the code is pending.
    pass_ends_at: UtcDateTime | None
    #: When the device last made a request its token was accepted on, to the
    #: minute (`auth.SEEN_EVERY`). Null until it has.
    last_seen_at: UtcDateTime | None
    #: Seen within `stations.ONLINE_WITHIN` of `judged_at`.
    online: bool
    #: The server's clock as it judged `online`. The client reads `last_seen_at`
    #: against it rather than its own clock, so neither a device's clock nor
    #: when the admin's page first drew decides how long ago a device was seen.
    judged_at: UtcDateTime
    #: What the device last reported of itself; `StationReport` has what each
    #: is. All null until it has reported.
    reported_at: UtcDateTime | None
    reported_browser: str | None
    reported_cameras: int | None
    wedge_seen_at: UtcDateTime | None
    #: The USB printers its browser was granted, as last reported; null where
    #: the browser offers no WebUSB or has not said.
    reported_usb_printers: list[UsbPrinter] | None
    #: The printers an admin declared on it, oldest first.
    printers: list[PrinterOut]


class StationCodeOut(BaseModel):
    """The one time the secret leaves the server: the code the admin shows.

    The client puts it in the fragment of the enrolment address, so the camera
    app that reads it never sends it to the server; only the enrolment page's
    own request does.
    """

    station: StationOut
    secret: str


class StationRedeem(BaseModel):
    """A device presenting the secret it read from the code."""

    secret: str = Field(min_length=1, max_length=STATION_SECRET_LENGTH)


class StationTokenOut(Token):
    """A redeemed code: a session for the station, and the name it was given."""

    label: str


class LecternPassOut(BaseModel):
    """A Lectern's own pass: its name and when it ends. Names no account."""

    label: str
    ends_at: UtcDateTime


class LecternTokenOut(LecternPassOut):
    """A redeemed Lectern code: the terminal's token, its name and its end.

    **No `user`**, unlike a station's: a Lectern acts as nobody, and the
    admin who joined it is nothing a public screen should be handed.
    """

    access_token: str
    token_type: str = "bearer"  # noqa: S105  the OAuth token type, not a secret


#: The longest code an admin may type. The code is eight characters; this
#: leaves room for the separator and spaces a person adds, and no more.
DEVICE_CODE_INPUT_MAX = 16


class DeviceAskIn(BaseModel):
    """A device asking an admin to join it, and the name it proposes."""

    kind: StationKind = StationKind.STATION
    label: str = Field(min_length=1, max_length=STATION_LABEL_MAX)

    @field_validator("label")
    @classmethod
    def tidy(cls, value: str) -> str:
        """`StationOpen.tidy`'s rule: the name is what the admin approves it by."""
        return _tidy_label(value)


class DeviceAskOut(BaseModel):
    """What the asking device keeps: the code it shows and the secret it polls with.

    **The code is for the admin's eyes and approves nothing alone**; the
    secret never leaves the device's memory, and an approval becomes a
    station only for whoever holds it.
    """

    code: str
    secret: str
    expires_at: UtcDateTime


class DevicePollOut(BaseModel):
    """What a waiting device hears: null while it waits, else the kind an admin joined it as.

    Never a token. The device spends its secret at that kind's own redemption
    route, as it would a code an admin showed it.
    """

    approved_as: StationKind | None


class DeviceCode(BaseModel):
    """The code a waiting device shows, as an admin typed it."""

    code: str = Field(min_length=1, max_length=DEVICE_CODE_INPUT_MAX)


class DeviceWaitingOut(BaseModel):
    """A waiting device, as the admin who typed its code sees it before approving.

    The name and the kind are the device's own proposal; `address` is where
    the ask came from, the one detail a stranger's ask cannot choose. Behind a
    reverse proxy it is the proxy's.
    """

    label: str
    kind: StationKind
    address: str
    created_at: UtcDateTime
    expires_at: UtcDateTime


class DeviceApprove(DeviceCode):
    """An admin joining a waiting device: the kind it becomes and, for a station, its member.

    **The admin's choice, not the device's**: the kind asked for is only
    proposed. A station names the member it acts as; a Lectern names nobody.
    """

    kind: StationKind
    user_id: RowIdField | None = None

    @model_validator(mode="after")
    def names_a_member_only_for_a_station(self) -> Self:
        """`StationOpen`'s rule, the same 422."""
        _refuse_a_member_unless_a_station(self.kind, self.user_id)
        return self


class StationRename(BaseModel):
    """An admin renaming a joined device: the name its list and its own screen show."""

    label: str = Field(min_length=1, max_length=STATION_LABEL_MAX)

    @field_validator("label")
    @classmethod
    def tidy(cls, value: str) -> str:
        """`StationOpen.tidy`'s rule."""
        return _tidy_label(value)


#: The most cameras a report may claim. A phone lists two to four; past this a
#: number is no longer evidence of anything.
REPORTED_CAMERAS_MAX: Final = 16


class StationReport(BaseModel):
    """What a station reports of itself: evidence for the admin, never detection.

    **Every field is the device's own word**, so each is bounded and none is
    trusted for anything but showing. `browser` is the brand and version from
    `navigator.userAgentData` where the browser offers it; `cameras` how many
    video inputs `enumerateDevices()` lists; `wedge_input` whether keyboard
    wedge input arrived since the last report, which the server stamps with
    its own clock rather than taking a time from the device; `usb_printers` the
    USB printer class devices the browser was granted through WebUSB, null
    where it offers no WebUSB. The page sends only printer class devices, and
    nothing here can check that: the class is the device's word too.
    """

    browser: str | None = Field(default=None, max_length=REPORTED_BROWSER_MAX)
    cameras: int | None = Field(default=None, ge=0, le=REPORTED_CAMERAS_MAX)
    wedge_input: bool = False
    usb_printers: list[UsbPrinter] | None = Field(default=None, max_length=REPORTED_USB_PRINTERS_MAX)

    @field_validator("browser")
    @classmethod
    def tidy(cls, value: str | None) -> str | None:
        """One line; a brand that normalises to nothing is no report of one."""
        if value is None:
            return None
        return one_line_without_invisible_characters(value) or None


class PrinterIn(BaseModel):
    """An admin declaring a printer on a station: its name, and what it is loaded with.

    **Exactly one of `paper` and `stock`**, as `models.Printer` stores it. The
    stock is checked against the library's stocks by the route, which reads
    the database.
    """

    name: str = Field(min_length=1, max_length=PRINTER_NAME_MAX)
    paper: PaperSize | None = None
    stock: str | None = Field(default=None, min_length=1, max_length=STOCK_NAME_MAX)

    @field_validator("name")
    @classmethod
    def tidy(cls, value: str) -> str:
        """One line, and a name that normalises to nothing is refused."""
        cleaned = one_line_without_invisible_characters(value)
        if not cleaned:
            raise ValueError("A printer needs a name.")
        return cleaned

    @model_validator(mode="after")
    def loaded_with_one_thing(self) -> Self:
        """Neither or both is a 422: a printer holds paper or labels, never both."""
        if (self.paper is None) == (self.stock is None):
            raise ValueError("A printer is loaded with a paper size or a label stock, not both.")
        return self
