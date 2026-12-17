# Copyright (C) 2026 Sebastian Ryszard Kruk (dev@kruk.me)
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>
#
"""Re-export shim for backward compatibility.

All model definitions have been split into domain-specific modules:

- :mod:`app.db.auth`          — User, Role, Permission, TokenBlocklist, ConsentRecord
- :mod:`app.db.core`          — Work, Expression, Manifestation, Item, DuplicateCandidate,
                                ITEM_STATUSES
- :mod:`app.db.contributions` — Contributor, WorkContribution, ExpressionContribution,
                                ManifestationContribution, WorkPart (shared FRBRoo events)
- :mod:`app.db.audio`         — MANIFESTATION_AUDIO_META_KEYS (+ shared event re-exports)
- :mod:`app.db.video`         — MANIFESTATION_VIDEO_META_KEYS, video role vocabularies
- :mod:`app.db.games`         — ContainerAggregation, MANIFESTATION_GAME_META_KEYS
- :mod:`app.db.settings`      — LLMTelemetry, InstanceSettings
- :mod:`app.db.social`        — SharedCollection

Existing imports of the form ``from app.db.models import Work`` continue to
work unchanged thanks to this shim.
"""

from app.db.audio import MANIFESTATION_AUDIO_META_KEYS  # noqa: F401
from app.db.auth import (  # noqa: F401
    AccountActionToken,
    AccountTokenPurpose,
    ConsentRecord,
    Household,
    HouseholdInvite,
    HouseholdMember,
    OAuthExchangeCode,
    Permission,
    PersonalAccessToken,
    Role,
    TokenBlocklist,
    User,
    UserFriendship,
    role_permissions,
    user_roles,
)
from app.db.contributions import (  # noqa: F401
    EXPRESSION_CONTRIBUTION_ROLES,
    WORK_CONTRIBUTION_ROLES,
    Contributor,
    ExpressionContribution,
    WorkContribution,
    WorkPart,
    WorkSeriesMembership,
)
from app.db.core import (  # noqa: F401
    COLLECTION_STATUSES,
    DUPLICATE_CANDIDATE_STATUSES,
    DUPLICATE_ENTITY_TIERS,
    DUPLICATE_STATUS_DISMISSED,
    DUPLICATE_STATUS_MERGED,
    DUPLICATE_STATUS_PENDING,
    ITEM_STATUSES,
    ITEM_VISIBILITIES,
    OFFLINE_STUB_STATUSES,
    PROGRESS_STATUSES,
    WORK_LINK_CANDIDATE_STATUSES,
    WORK_LINK_RESOLUTION_SOURCES,
    WORK_RELATION_TYPES,
    BoardgameMechanic,
    DuplicateCandidate,
    EntityAuditLog,
    ETLPluginRun,
    Expression,
    ImageScan,
    Item,
    ItemCustodyEvent,
    ItemStatusLog,
    ItemTag,
    Manifestation,
    MediaCategory,
    MediaFormat,
    MetadataRefetchLog,
    OfflineScanStub,
    RawMetadataSnapshot,
    SemanticLink,
    Tag,
    UserCollection,
    UserCollectionItem,
    UserItemReadingState,
    UserWorkIntent,
    Work,
    WorkExpansionLink,
    WorkLinkCandidate,
    WorkRelation,
)
from app.db.federation import (  # noqa: F401
    ActivityStatus,
    FederationActivity,
    FederationActor,
    FederationConsent,
    FederationFollower,
    FederationInstance,
    FollowStatus,
    TrustLevel,
)
from app.db.games import MANIFESTATION_GAME_META_KEYS, ContainerAggregation  # noqa: F401
from app.db.lending import LoanRequest  # noqa: F401
from app.db.puzzle import MANIFESTATION_PUZZLE_META_KEYS  # noqa: F401
from app.db.roadmap import ReadingRoadmap, RoadmapItem  # noqa: F401
from app.db.settings import InstanceSettings, LLMTelemetry, ScanTelemetry  # noqa: F401
from app.db.social import (  # noqa: F401
    EscalationRequest,
    FeedbackComment,
    FeedbackItem,
    Notification,
    SharedCollection,
    SocialFeedback,
    SocialNote,
)
from app.db.video import (  # noqa: F401
    EXPRESSION_VIDEO_ROLES,
    MANIFESTATION_VIDEO_META_KEYS,
    MANIFESTATION_VIDEO_ROLES,
    WORK_VIDEO_ROLES,
    ManifestationContribution,
)

# db is imported here so that ``from app.db.models import db`` also continues to work.
from . import db  # noqa: F401
