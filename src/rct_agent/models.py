from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

BridgeMode = Literal["disabled", "observe_only", "enabled"]
RideStatusName = Literal["closed", "open", "testing", "simulating"]
StaffTypeName = Literal["handyman", "mechanic", "security", "entertainer"]
MarketingCampaignName = Literal[
    "free_park_entry",
    "free_ride",
    "half_price_park_entry",
    "free_food_or_drink",
    "park_advert",
    "ride_advert",
]
ResearchCategoryName = Literal[
    "transport",
    "gentle",
    "rollercoaster",
    "thrill",
    "water",
    "shop",
    "scenery",
]
RideSetSettingName = Literal[
    "mode",
    "departure",
    "minWaitingTime",
    "maxWaitingTime",
    "operation",
    "inspectionInterval",
    "music",
    "musicType",
    "liftHillSpeed",
    "numCircuits",
    "rideType",
]


class BridgeModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class BridgeConfigState(BridgeModel):
    port: int
    mode: BridgeMode
    auto_follow_camera: bool
    allow_time_control: bool
    allow_raw_actions: bool


class GameDateInfo(BridgeModel):
    year: int
    month: int
    day: int
    ticks_elapsed: int
    months_elapsed: int
    month_progress: int


class PingResult(BridgeModel):
    ok: bool
    api_version: int
    game_mode: str
    paused: bool
    game_speed: int
    has_ui: bool
    bridge: BridgeConfigState


class GameStatusResult(BridgeModel):
    game_mode: str
    paused: bool
    game_speed: int
    has_ui: bool
    date: GameDateInfo
    scenario_status: str
    park_rating_warning_days: int | None = None
    bridge: BridgeConfigState


class WorldCoordsXYZ(BridgeModel):
    x: int
    y: int
    z: int


class ActionOutcome(BridgeModel):
    ok: bool
    error: int | None = None
    error_title: str | None = None
    error_message: str | None = None
    cost: int | None = None
    position: WorldCoordsXYZ | None = None
    result: dict[str, Any] | None = None
    ride_id: int | None = None
    peep_id: int | None = None
    placed: bool | None = None
    place_error: str | None = None
    direction: int | None = None
    rolled_back: bool | None = None
    next_cursor: dict[str, int] | None = None
    piece_count: int | None = None
    preset_used: str | None = None
    closing_tokens: list[str] | None = None
    placed_count: int | None = None
    closed_circuit: bool | None = None
    num_trains: int | None = None
    mode: int | None = None
    has_on_ride_photo: bool | None = None
    has_block_brakes: bool | None = None
    failed_index: int | None = None
    failed_piece: str | None = None
    entrance: dict[str, int] | None = None
    exit: dict[str, int] | None = None
    auto_connected_entrance: bool | None = None
    auto_connected_exit: bool | None = None
    queue_tiles_placed: int | None = None
    path_tile_x: int | None = None
    path_tile_y: int | None = None
    valid_slots: list[dict[str, int]] | None = None
    end_cursor: dict[str, int] | None = None


class SceneryBatchItemResult(BridgeModel):
    tile_x: int
    tile_y: int
    ok: bool
    error_message: str | None = None


class SceneryBatchResult(BridgeModel):
    placed_count: int
    failed_count: int
    total_cost: int
    results: list[SceneryBatchItemResult]


class ScenarioObjectiveInfo(BridgeModel):
    type: str
    guests: int
    year: int
    length: int
    excitement: int
    park_value: int
    monthly_income: int


class ParkMessageInfo(BridgeModel):
    type: str
    text: str
    month: int
    day: int
    tick_count: int
    is_archived: bool


class WeatherSummary(BridgeModel):
    current: str
    temperature: int
    next: str
    next_temperature: int


class ObjectiveCoasterStatus(BridgeModel):
    ride_id: int
    name: str
    status: str
    excitement: int
    length: int
    qualifies: bool
    reason: str | None = None


class ObjectiveProgressResult(BridgeModel):
    scenario_name: str
    scenario_status: str
    objective_type: str
    summary: str
    current_value: int
    target_value: int
    remaining: int
    percent_complete: int
    has_deadline: bool
    deadline_year: int | None = None
    months_remaining: int | None = None
    urgency: str
    park_rating: int
    park_rating_health: str | None = None
    park_rating_warning_days: int | None = None
    min_required_rating: int | None = None
    rating_ok: bool
    suggested_guest_maximum: int | None = None
    soft_cap_gap: int | None = None
    bank_loan: int | None = None
    loan_repaid: bool | None = None
    qualifying_coasters: list[ObjectiveCoasterStatus] | None = None
    non_qualifying_coasters: list[ObjectiveCoasterStatus] | None = None
    recommended_actions: list[str] = Field(default_factory=list)


class ParkSummaryResult(BridgeModel):
    park_name: str
    scenario_name: str
    scenario_details: str
    scenario_status: str
    objective: ScenarioObjectiveInfo
    objective_progress: ObjectiveProgressResult | None = None
    date: GameDateInfo
    cash: int
    bank_loan: int
    max_bank_loan: int
    park_rating: int
    guests: int
    suggested_guest_maximum: int
    entrance_fee: int
    park_value: int
    company_value: int
    park_size: int
    is_open: bool
    no_money: bool
    free_park_entry: bool
    unlock_all_prices: bool
    num_rides: int
    num_staff: int
    weather: WeatherSummary
    recent_messages: list[ParkMessageInfo] = Field(default_factory=list)


class FinancesResult(BridgeModel):
    cash: int
    bank_loan: int
    max_bank_loan: int
    park_value: int
    company_value: int
    total_admissions: int
    total_income_from_admissions: int
    monthly_expenditure: dict[str, list[int]]


class ResearchItemInfo(BridgeModel):
    type: str
    category: str
    object_index: int
    ride_type: int | None = None
    name: str | None = None


class ResearchResult(BridgeModel):
    funding: int
    priorities: list[str]
    stage: str
    progress: int
    expected_month: int | None = None
    expected_day: int | None = None
    last_researched_item: ResearchItemInfo | None = None
    expected_item: ResearchItemInfo | None = None
    invented_count: int
    uninvented_count: int
    invented_items: list[ResearchItemInfo] = Field(default_factory=list)
    uninvented_items: list[ResearchItemInfo] = Field(default_factory=list)


class EntranceCoord(BridgeModel):
    tile_x: int
    tile_y: int
    z: int
    direction: int


class OwnedBounds(BridgeModel):
    min_x: int
    min_y: int
    max_x: int
    max_y: int
    owned_tile_count: int


class PurchasableLandRect(BridgeModel):
    x1: int
    y1: int
    x2: int
    y2: int
    tiles: int
    estimated_cost: int


class PurchasableLandSummary(BridgeModel):
    min_x: int
    min_y: int
    max_x: int
    max_y: int
    tile_count: int
    adjacent_sample_rect: PurchasableLandRect | None = None


class MapOverviewResult(BridgeModel):
    width: int
    height: int
    park_entrances: list[EntranceCoord] = Field(default_factory=list)
    owned_bounds: OwnedBounds | None = None
    land_price: int | None = None
    construction_rights_price: int | None = None
    land_for_sale: PurchasableLandSummary | None = None
    construction_rights_for_sale: PurchasableLandSummary | None = None
    num_rides: int
    num_guests: int
    num_staff: int
    num_litter: int


class CompactTileInfo(BridgeModel):
    tile_x: int
    tile_y: int
    surface_z: int
    slope: int
    water_height: int
    owned: bool
    construction_rights: bool
    land_for_sale: bool | None = None
    construction_rights_for_sale: bool | None = None
    has_path: bool
    has_queue: bool
    has_ride: bool
    ride_ids: list[int] = Field(default_factory=list)
    has_scenery: bool
    has_entrance: bool
    elements: list[dict[str, Any]] | None = None


class MapRegionResult(BridgeModel):
    x: int
    y: int
    width: int
    height: int
    ascii_legend: str
    ascii_map: list[str]
    tiles: list[CompactTileInfo]


class TileCoordZ(BridgeModel):
    tile_x: int
    tile_y: int
    z: int


class BuildableCandidate(BridgeModel):
    tile_x: int
    tile_y: int
    width: int
    height: int
    surface_z: int
    flat: bool
    nearest_path_distance: int | None = None
    nearest_path_tile: TileCoordZ | None = None


class FindBuildableAreaResult(BridgeModel):
    width: int
    height: int
    candidates: list[BuildableCandidate]


class PathNeighbor(BridgeModel):
    direction: int | None = None
    tile_x: int
    tile_y: int
    z: int
    is_queue: bool
    ride_id: int | None = None


class PathConnectionsResult(BridgeModel):
    tile_x: int
    tile_y: int
    z: int
    found: bool
    connected_neighbors: list[PathNeighbor] = Field(default_factory=list)


class Footprint(BridgeModel):
    width: int
    height: int


class RideCatalogEntry(BridgeModel):
    object_index: int
    identifier: str
    legacy_identifier: str = ""
    name: str
    description: str
    ride_types: list[int]
    primary_ride_type: int
    ride_type_name: str = ""
    category: str = ""
    invented: bool
    is_stall: bool
    flat_track_type: int | None = None
    footprint: Footprint | None = None
    special_elements: list[str] = Field(default_factory=list)
    max_height: int | None = None
    min_drop_height: int | None = None
    min_num_drops: int | None = None
    supported_modes: list[dict[str, Any]] = Field(default_factory=list)
    operating_range: dict[str, int] | None = None
    allow_music: bool = False


class MusicCatalogEntry(BridgeModel):
    object_index: int
    identifier: str
    name: str


class RideTrackPartInfo(BridgeModel):
    type: int
    token: str
    description: str
    track_group: str
    begin_direction: int
    end_direction: int
    begin_slope: int
    end_slope: int
    begin_bank: int
    end_bank: int
    begin_z: int
    end_z: int
    length: int
    allows_chain_lift: bool
    is_banked: bool
    is_inversion: bool
    is_helix: bool
    is_sloped_turn: bool


class RideTrackPartsResult(BridgeModel):
    ride_type: int
    ride_type_name: str
    category: str
    max_height: int
    min_drop_height: int | None = None
    min_num_drops: int | None = None
    special_elements: list[str] = Field(default_factory=list)
    recommended_macros: list[str] = Field(default_factory=list)
    parts: list[RideTrackPartInfo] = Field(default_factory=list)


class PathSurfaceEntry(BridgeModel):
    object_index: int
    identifier: str
    name: str
    flags: int
    is_queue: bool | None = None
    editor_only: bool | None = None


class PathObjectEntry(BridgeModel):
    object_index: int
    identifier: str
    name: str
    kind: str | None = None


class PathCatalogResult(BridgeModel):
    surfaces: list[PathSurfaceEntry]
    railings: list[PathObjectEntry]
    additions: list[PathObjectEntry]
    entrance_styles: list[PathObjectEntry] = Field(default_factory=list)
    dominant_park_surface: dict[str, Any] | None = None
    dominant_park_railings: dict[str, Any] | None = None


class SceneryGroupSummary(BridgeModel):
    object_index: int
    identifier: str
    name: str
    invented: bool
    item_count: int
    sample_items: list[dict[str, Any]] = Field(default_factory=list)


class SurfaceCatalogResult(BridgeModel):
    surfaces: list[PathObjectEntry]
    edges: list[PathObjectEntry]


class FlattenLandOutcome(ActionOutcome):
    target_z: int
    flat_tiles: int
    total_tiles: int
    steps_applied: int


class DecorateRideResult(BridgeModel):
    ok: bool
    style: str | None = None
    scenery_group: str | None = None
    total_placed: int = 0
    trees_placed: int = 0
    flowers_shrubs_placed: int = 0
    props_placed: int = 0
    focal_placed: int = 0
    path_furniture_placed: int = 0
    total_cost: int = 0
    bounds: dict[str, int] | None = None
    error_message: str | None = None


class BuildQueueLineResult(BridgeModel):
    ok: bool
    connected: bool | None = None
    tiles_placed: int = 0
    cost: int = 0
    doorway_tile_x: int | None = None
    doorway_tile_y: int | None = None
    error_message: str | None = None


class SceneryCatalogEntry(BridgeModel):
    object_type: Literal["small_scenery", "large_scenery", "wall", "banner"]
    object_index: int
    identifier: str
    name: str
    price: int | None = None
    invented: bool
    category: str | None = None
    scenery_groups: list[str] = Field(default_factory=list)


class TrackSegmentInfo(BridgeModel):
    type: int
    description: str
    begin_direction: int
    end_direction: int
    begin_slope: int
    end_slope: int
    begin_bank: int
    end_bank: int
    begin_z: int
    end_z: int
    end_x: int
    end_y: int
    length: int
    allows_chain_lift: bool
    is_banked: bool
    is_inversion: bool


class RideStationInfo(BridgeModel):
    station_index: int
    start: TileCoordZ | None = None
    entrance: EntranceCoord | None = None
    exit: EntranceCoord | None = None
    length: int
    queue_time: int


class RideSummary(BridgeModel):
    id: int
    name: str
    type: int
    category: str | None = None
    object_identifier: str
    object_name: str
    classification: str
    status: str
    price: list[int]
    excitement: int
    intensity: int
    nausea: int
    total_customers: int
    guest_count: int
    total_profit: int
    income_per_hour: int
    profit: int
    running_cost: int
    value: int
    age: int
    downtime: int
    reliability: int
    inspection_interval: int
    stations: list[RideStationInfo] = Field(default_factory=list)


class RideDetailsResult(RideSummary):
    mode: int
    mode_name: str | None = None
    supported_modes: list[dict[str, Any]] = Field(default_factory=list)
    operating_range: dict[str, int] | None = None
    depart_flags: int | None = None
    min_waiting_time: int
    max_waiting_time: int
    min_lift_hill_speed: int | None = None
    lift_hill_speed: int
    max_lift_hill_speed: int
    music: int | None = None
    music_name: str | None = None
    allow_music: bool = False
    station_style: int | None = None
    satisfaction: int | None = None
    popularity: int | None = None
    num_vehicles: int
    min_cars_per_train: int | None = None
    max_cars_per_train: int | None = None
    has_on_ride_photo: bool | None = None
    has_block_brakes: bool | None = None
    photo_price: int | None = None
    recommended_queue_length: int | None = None
    track_piece_count: int


class StaffMemberInfo(BridgeModel):
    id: int
    name: str
    staff_type: str
    tile_x: int
    tile_y: int
    z: int
    orders: int
    costume: str | int
    patrol_tile_count: int


class GuestAverages(BridgeModel):
    happiness: float
    energy: float
    hunger: float
    thirst: float
    nausea: float
    toilet: float
    cash: float


class GuestThoughtStat(BridgeModel):
    type: str
    text: str
    count: int
    percentage: float


class GuestSummaryResult(BridgeModel):
    total_guests: int
    in_park_guests: int
    lost_guests: int
    litter_count: int
    averages: GuestAverages
    top_thoughts: list[GuestThoughtStat] = Field(default_factory=list)


class GuestInfo(BridgeModel):
    id: int
    name: str
    tile_x: int
    tile_y: int
    z: int
    happiness: int
    energy: int
    hunger: int
    thirst: int
    nausea: int
    toilet: int
    cash: int
    is_lost: bool
    thoughts: list[str] = Field(default_factory=list)


class GameEventRecord(BridgeModel):
    seq: int
    type: str
    timestamp_ms: int
    date: GameDateInfo
    data: dict[str, Any] = Field(default_factory=dict)


class CaptureImageResult(BridgeModel):
    filename: str
    tile_x: int | None = None
    tile_y: int | None = None
    width: int | None = None
    height: int | None = None
    zoom: int
    rotation: int
    file_path: str | None = None


class StepSimulationResult(BridgeModel):
    ticks_advanced: int
    days_advanced: int
    paused: bool
    game_speed: int
    scenario_status: str | None = None
    stopped_by_scenario_end: bool | None = None
    park_summary: ParkSummaryResult
    events: list[GameEventRecord] = Field(default_factory=list)


class HeadlessRunSummary(BridgeModel):
    scenario_name: str
    scenario_path: str
    outcome: Literal["won", "lost", "max_turns", "interrupted", "process_exited"]
    scenario_status: str
    objective_type: str = ""
    objective_summary: str = ""
    turns: int = 0
    elapsed_seconds: float = 0.0
    final_date: GameDateInfo | None = None
    park_rating: int | None = None
    guests: int | None = None
    cash: int | None = None
    bank_loan: int | None = None
    park_value: int | None = None
    company_value: int | None = None
    num_rides: int | None = None
    save_path: str | None = None
    screenshot_path: str | None = None
    timelapse_gif_path: str | None = None
    report_path: str | None = None


class FootpathLineStep(BridgeModel):
    tile_x: int
    tile_y: int
    z: int
    ok: bool
    error_message: str | None = None


class FootpathLineResult(BridgeModel):
    placed_count: int
    failed_count: int
    steps: list[FootpathLineStep]
