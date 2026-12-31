// Copyright (C) 2026 Sebastian Ryszard Kruk (dev@kruk.me)
//
// This program is free software: you can redistribute it and/or modify
// it under the terms of the GNU Affero General Public License as published
// by the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// This program is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
// GNU Affero General Public License for more details.
//
// You should have received a copy of the GNU Affero General Public License
// along with this program.  If not, see <https://www.gnu.org/licenses/>
//

/** TypeScript types for the FRBR data model used by the iqoqo API. */

/** Common metadata fields for a Conceptual Work (F1). */
export interface WorkMeta {
  genres?: string[];
  subjects?: string[];
  tags?: string[];
  description?: string;
  original_publication_year?: number;
  authors?: string[];
  [key: string]: unknown;
}

export interface SeriesNeighborWork {
  id: number;
  title: string;
  cover_url?: string | null;
  manifestation_id?: number | null;
  sequence?: number;
  sequence_order?: number;
  volume_label?: string | null;
}

export interface RelatedSequenceLink {
  id: number;
  title: string;
  cover_url?: string | null;
}

export interface RelatedSequenceLinks {
  predecessors: RelatedSequenceLink[];
  successors: RelatedSequenceLink[];
}

export interface WorkSeriesMembership {
  id?: number;
  series_work_id: number;
  title?: string;
  sequence: number;
  sequence_order?: number;
  volume_label?: string | null;
  source?: string;
  external_series_id?: string | null;
  total_entries?: number;
  previous_work?: SeriesNeighborWork | null;
  next_work?: SeriesNeighborWork | null;
}

export interface SeriesShelfEntry {
  id: number;
  work_id: number;
  series_work_id: number;
  title: string;
  authors: string[];
  cover_url?: string | null;
  manifestation_id?: number | null;
  content_type?: string | null;
  sequence: number;
  sequence_order: number;
  volume_label?: string | null;
  source: string;
  external_series_id?: string | null;
  user_owns: boolean;
  owned_item_id?: number | null;
  work_reading_status?: string | null;
  in_wishlist: boolean;
}

export interface SeriesShelfPayload {
  series: {
    id: number;
    title: string;
    work_kind?: string | null;
    meta?: Record<string, unknown>;
  };
  entries: SeriesShelfEntry[];
  summary: {
    total_entries: number;
    owned_count: number;
    read_count: number;
    wishlist_count: number;
  };
  pagination: {
    total: number;
    limit: number;
    offset: number;
    has_more: boolean;
  };
}

export interface SeriesFetchResult {
  work_id: number;
  attached: WorkSeriesMembership[];
  skipped_manual: number;
  providers_checked: string[];
}

/**
 * A distinct intellectual or artistic creation.
 * E.g., The abstract concept of "The Lord of the Rings".
 */
export interface Work {
  id: number;
  title: string;
  authors: string[];
  meta: WorkMeta;
  container_work_id?: number | null;
  series_memberships?: WorkSeriesMembership[];
  work_reading_status?: string | null;
  completed_manifestation_ids?: number[];
}

/**
 * The intellectual or artistic realization of a work.
 * E.g., The original English text of "The Lord of the Rings", or a French translation.
 */
export interface Expression {
  id: number;
  work_id: number;
  content_type: string;
  language: string;
  format?: string;
  kind?: string;
  meta?: Record<string, unknown>;
}

/**
 * Controlled vocabulary for {@link Expression.kind} (mirrors `app.db.core.EXPRESSION_KINDS`).
 *
 * `live_performance` — a concert / gig / live-recorded realization of a Work.
 * An absent/empty kind means a studio (ordinary) realization.
 */
export const EXPRESSION_KINDS = ["live_performance"] as const;

/** Manifestation reference within a WorkDetail or ExpressionDetail view. */
export interface WorkDetailManifestation {
  id: number;
  expression_id?: number;
  work_id?: number;
  title?: string;
  isbn13?: string | null;
  ean?: string | null;
  upc?: string | null;
  publisher?: string | null;
  format?: string | null;
  format_type?: string | null;
  year?: number | string | null;
  issue_number?: string | null;
  cumulative_issue_number?: number | null;
  volume?: string | null;
  publication_year?: number | null;
  publication_month?: number | null;
  ean_addon?: string | null;
  full_barcode?: string | null;
  cover_url?: string | null;
  user_owns?: boolean;
  meta?: Record<string, unknown>;
}

/** Expression representation within a WorkDetail view. */
export interface WorkDetailExpression {
  id: number;
  work_id: number;
  content_type?: string | null;
  language?: string | null;
  kind?: string | null;
  is_live_performance?: boolean;
  manifestations: WorkDetailManifestation[];
}

/** Detailed view payload for a Conceptual Work. */
export interface WorkDetail {
  id: number;
  title: string;
  authors: string[];
  issn?: string | null;
  eissn?: string | null;
  work_kind?: string | null;
  meta?: Record<string, unknown>;
  contributions?: Record<string, unknown>;
  expressions: WorkDetailExpression[];
  series_memberships?: WorkSeriesMembership[];
  related_sequence_links?: RelatedSequenceLinks;
  work_reading_status?: string | null;
  completed_manifestation_ids?: number[];
}

/** Detailed view payload for an Expression entity. */
export interface ExpressionDetail {
  id: number;
  work_id: number;
  work_title: string;
  authors: string[];
  content_type?: string | null;
  language?: string | null;
  kind?: string | null;
  is_live_performance?: boolean;
  contributions?: Record<string, unknown>;
  manifestations: WorkDetailManifestation[];
}

import type { MediaFormat, MediaCategory, ImageType, CollectionStatus, ProgressStatus } from "./taxonomy";
export * from "./taxonomy";

/** Additional image attached to a manifestation (e.g., disc, inlay). */
export interface AdditionalImage {
  url: string;
  label: ImageType | string;
  added_at: string;
}

/** Metadata lookup providers selected according to the manifestation's media category. */
export type MediaStrategy = "google_books" | "tmdb" | "discogs" | "musicbrainz" | "bgg" | "igdb";

/** Common metadata fields for a Manifestation (F3). */
export interface ManifestationMeta {
  additional_images?: AdditionalImage[];
  format?: MediaFormat | "series" | "Series";
  content_type?: MediaCategory;
  media_strategy?: MediaStrategy;
  catalog_number?: string;
  pressing_number?: string;
  matrix_number?: string;
  label?: string;
  disc_count?: number;
  track_list?: Array<{
    position: string;
    title: string;
    duration_seconds: number;
  }>;
  // Video-specific
  resolution?: string;
  aspect_ratio?: string;
  video_format?: string;
  audio_formats?: string[];
  region_code?: string;
  run_time_minutes?: number;
  // Game-specific
  min_players?: number;
  max_players?: number;
  playtime_minutes?: number;
  min_age?: number;
  game_mechanics?: string[];
  designer?: string;
  [key: string]: unknown;
}

/**
 * The physical embodiment of an expression of a work.
 * E.g., A specific 2004 paperback edition of "The Lord of the Rings" by a specific publisher.
 */
export interface Manifestation {
  id: number;
  expression_id: number;
  work_id?: number | null;
  container_work_id?: number | null;
  isbn13?: string;
  upc?: string;
  ean?: string;
  ean_addon?: string | null;
  full_barcode?: string | null;
  issue_number?: string | null;
  cumulative_issue_number?: number | null;
  volume?: string | null;
  publication_year?: number | null;
  publication_month?: number | null;
  publication_date?: string | null;
  issn?: string | null;
  eissn?: string | null;
  work_kind?: string | null;
  publisher?: string;
  format_type?: string;
  format?: string;
  year?: number;
  cover_url?: string | null;
  owner_count?: number;
  meta: ManifestationMeta;
  work_reading_status?: string | null;
  completed_manifestation_ids?: number[];
  completed_via_other_edition?: boolean;
}

/** * Global Catalog Entry DTO (Returned by /manifestations).
 * This flattens Work/Expression fields into the Manifestation for UI consumption.
 */
export interface CatalogEntry extends Manifestation {
  title: string;
  authors: string[];
  cover_url?: string | null;
  cover_status?: string | null;
  user_owns: boolean;
  /** Work ID if available */
  work_id?: number | null;
  /** Item ID if the authenticated user owns this manifestation */
  item_id?: number | null;
  /** Wishlist Item ID (intent ID) if the user has it in wishlist */
  wishlist_item_id?: number | null;
  /** Expression content_type (e.g. "text", "music", "movie", "audiobook", "board_game", "puzzle"). */
  content_type?: string | null;
  /** Expression kind (e.g. "live_performance" for concerts), if set. */
  expression_kind?: string | null;
  /** Convenience flag: true when the Expression is a live performance. */
  is_live_performance?: boolean;
  /** Anonymized average reading duration in minutes across public items. */
  average_reading_minutes?: number | null;
  /** Server-derived display projection for manifestation metadata. */
  display?: DisplayProjection | null;
}

/** Item-scoped reading duration and transition elapsed-days summary. */
export interface ReadingDurationSummary {
  total_minutes: number;
  sessions_count: number;
  started_at?: string | null;
  finished_at?: string | null;
  elapsed_days?: number | null;
}

/** Per-member isolated reading session entry on an accessible/household Item (C190). */
export interface PersonalReadingSessionEntry {
  duration_minutes: number;
  pages_read?: number | null;
  note?: string | null;
  logged_at?: string | null;
}

/** Per-member personal reading progress summary on a shared/owned Item (C190). */
export interface MyReadingSummary extends ReadingDurationSummary {
  user_id?: string;
  item_id?: number;
  status?: ProgressStatus | string | null;
  reading_sessions?: PersonalReadingSessionEntry[];
  completed_at?: string | null;
  updated_at?: string | null;
}

/** Household membership entry (C190). */
export interface HouseholdMemberEntry {
  id: number;
  household_id: number;
  user_id: string;
  username?: string | null;
  public_username?: string | null;
  display_name?: string | null;
  role: "owner" | "member";
  auto_share_items: boolean;
  joined_at?: string | null;
  updated_at?: string | null;
}

/** Household invite link summary (C190). */
export interface HouseholdInviteEntry {
  id: number;
  household_id: number;
  role: "owner" | "member";
  max_uses: number;
  uses_count: number;
  expires_at?: string | null;
  revoked_at?: string | null;
  created_at?: string | null;
  is_active: boolean;
  invite_path?: string;
  invite_url?: string;
}

/** First-class Family / Home library group (C190). */
export interface Household {
  id: number;
  name: string;
  description?: string | null;
  created_by?: string | null;
  member_count: number;
  shared_item_count: number;
  my_role?: "owner" | "member" | null;
  auto_share_items: boolean;
  members: HouseholdMemberEntry[];
  invites: HouseholdInviteEntry[];
  created_at?: string | null;
  updated_at?: string | null;
}

/** Non-mutating invite preview metadata for `/household/join/[token]` (C190). */
export interface HouseholdInvitePreview {
  household_id: number;
  household_name: string;
  household_description?: string | null;
  member_count: number;
  role: "owner" | "member";
  expires_at?: string | null;
  already_member: boolean;
}

/** Existing copy owned by a household member returned during `/scan` check (C190). */
export interface HouseholdScanMatch {
  item_id: number;
  manifestation_id: number;
  household_id: number;
  owner_id: string;
  owner_display_name: string;
  owner_username?: string | null;
  physical_location?: string | null;
  status?: string | null;
  collection_status?: string | null;
  exact_manifestation: boolean;
}

/**
 * A single exemplar of a manifestation.
 * E.g., The specific dog-eared copy of the 2004 paperback sitting on *your* bookshelf.
 */
export interface Item {
  id: number;
  manifestation_id: number;
  owner_id: string;
  is_owner?: boolean;
  owner_name?: string | null;
  owner_username?: string | null;
  owner_display_name?: string | null;
  owner_count?: number;
  status: ProgressStatus;
  collection_status: CollectionStatus;
  condition?: string | null;
  local_barcode?: string | null;
  physical_location?: string | null;
  lent_to_user_id?: string | null;
  lent_to_name?: string | null;
  is_borrowed?: boolean;
  is_friend?: boolean;
  household_id?: number | null;
  household_name?: string | null;
  is_household_member?: boolean;
  is_hidden?: boolean;
  visibility?: "private" | "friends_only" | "shared" | "public";
  meta: Record<string, unknown>;
  added_at?: string;
  updated_at?: string;
  cover_status?: string | null;
  cover_url?: string | null;
  title?: string;
  isbn?: string;
  authors?: string[];
  tags?: string[];
  genres?: string[];
  publisher?: string;
  manifestation_meta?: Record<string, unknown>;
  display?: DisplayProjection;
  content_type?: string | null;
  map_insert_present?: boolean | null;
  build_status?: "sealed" | "built" | "incomplete" | "parted_out" | null;
  missing_pieces_count?: number | null;
  instructions_included?: boolean | null;
  box_condition?: string | null;
  work_type?: string | null;
  medium_type?: string | null;
  work_kind?: string | null;
  issn?: string | null;
  issue_number?: string | null;
  cumulative_issue_number?: number | null;
  volume?: string | null;
  publication_year?: number | null;
  publication_month?: number | null;
  format?: string | null;
  work_id?: number | null;
  work_title?: string | null;
  expression_id?: number | null;
  expression?: Pick<Expression, "id" | "content_type" | "language" | "kind">;
  work?: Pick<Work, "id" | "title" | "authors" | "meta" | "container_work_id" | "series_memberships">;
  reading_duration_summary?: ReadingDurationSummary;
  my_reading_summary?: MyReadingSummary | null;
}

/**
 * Display projection of manifestation metadata returned by the item detail API.
 */
export interface DisplayProjection {
  sections?: Record<string, unknown>;
  fields?: Record<string, unknown>;
  additional_details?: Array<{
    key: string;
    label: string;
    value: unknown;
  }>;
}

/** Backward compatible alias for ProgressStatus */
export type ItemStatus = ProgressStatus;

/** Work level shelf entry DTO */
export interface WorkShelfEntry {
  work_id: number;
  title: string;
  creators: string[];
  owned_manifestations: Array<{
    manifestation_id: number;
    item_id?: number;
    format: string;
    cover_url?: string | null;
  }>;
  total_items: number;
  work_reading_status?: string | null;
  completed_manifestation_ids?: number[];
}

/** Expression level shelf entry DTO */
export interface ExpressionShelfEntry {
  expression_id: number;
  content_type: string;
  language: string;
  work_title: string;
  creators: string[];
  owned_manifestations: Array<{
    manifestation_id: number;
    item_id?: number;
    format: string;
    cover_url?: string | null;
  }>;
  total_items: number;
}

/** Work part (F15 Complex Work) entry DTO */
export interface WorkPartEntry {
  part_work_id: number;
  title: string;
  sequence: number;
  manifestation_id?: number | null;
  cover_url?: string | null;
  item_id?: number | null;
}

/** API Response envelope */
export interface ApiResponse<T> {
  success: boolean;
  data: T | null;
  error: string | null;
  meta?: {
    page: number;
    limit: number;
    total: number;
    pages: number;
  };
  pagination?: {
    total: number;
    limit: number;
    offset: number;
    has_more: boolean;
  };
}

/** Dashboard statistics */
export interface DashboardStats {
  works: number;
  expressions: number;
  manifestations: number;
  items: number;
  total_items: number;
  lent_items: number;
  borrowed_items: number;
  to_read: number;
  items_available: number;
  items_want_to_read: number;
  items_lent: number;
  items_lost: number;
  items_wish_list: number;
  items_reading: number;
  items_read: number;
}

/** Barcode lookup metadata (books, audio, video, games) */
export interface IsbnMeta {
  Title: string;
  Authors: string[];
  data_source?: string;
  title?: string;
  author?: string;
  authors?: string[];
  Publisher?: string;
  Year?: string;
  Language?: string;
  "ISBN-13"?: string;
  Format?: string;
  format?: string;
  category?: string;
  set_number?: string;
  set_num?: string;
  barcode?: string;
  isbn?: string;
  identifier?: string;
  cover_url?: string;
  directors?: string[];
  Director?: string[];
  cast?: string[];
  Cast?: string[];
  mechanics?: string[];
  Mechanics?: string[];
  game_mechanics?: string[];
  Description?: string;
  description?: string;
  min_players?: number;
  max_players?: number;
  minPlayers?: number;
  maxPlayers?: number;
  runtime?: number;
  Runtime?: number;
  meta?: Record<string, unknown>;
  already_in_collection?: boolean;
  item_id?: number | null;
  manifestation_id?: number | null;
  discogs_id?: string;
  already_in_db?: boolean;
  candidates?: IsbnMeta[];
  issn?: string | null;
  eissn?: string | null;
  work_kind?: string | null;
  ean?: string | null;
  ean_addon?: string | null;
  full_barcode?: string | null;
  issue_number?: string | null;
  cumulative_issue_number?: number | null;
  volume?: string | null;
  publication_year?: number | null;
  publication_month?: number | null;
  cover_headline?: string | null;
  publisher?: string | null;
  status?: string;
  serial_disambiguation?: boolean;
  work?: {
    id: number;
    title: string;
    issn?: string | null;
    eissn?: string | null;
    work_kind?: string | null;
    publisher?: string | null;
  } | null;
  existing_issues?: Array<{
    manifestation_id: number;
    title?: string;
    issue_number?: string | null;
    cumulative_issue_number?: number | null;
    volume?: string | null;
    publication_year?: number | null;
    publication_month?: number | null;
    ean?: string | null;
    ean_addon?: string | null;
    full_barcode?: string | null;
    cover_headline?: string | null;
    cover_url?: string | null;
  }>;
  prefill?: {
    title?: string;
    issn?: string | null;
    ean?: string | null;
    publisher?: string | null;
    work_kind?: string;
    format?: string;
    format_type?: string;
  };
}

/** Visibility tier for user profiles and default items. */
export type ProfileVisibility = "public" | "friends_only" | "private";

/** User GDPR and privacy consent state. */
export interface ConsentRecord {
  consent_type?: string;
  is_granted?: boolean;
  policy_version?: string;
  timestamp?: string;
  telemetry?: boolean;
  federation?: boolean;
  [key: string]: boolean | string | undefined;
}

/** User profile */
export interface UserProfile {
  id: string;
  email: string;
  display_name?: string | null;
  public_username?: string | null;
  bio?: string | null;
  avatar_url?: string | null;
  visibility?: ProfileVisibility;
  default_item_visibility?: ProfileVisibility;
  consents?: ConsentRecord;
  roles?: string[];
  permissions?: string[];
  email_verified?: boolean;
  email_verified_source?: string | null;
  totp_enabled?: boolean;
  deletion?: { pending: boolean; expires_at: string | null };
  created_at?: string;
}

export type UserCollection = {
  id: number;
  name: string;
  parent_id: number | null;
  created_at: string | null;
};

export type TaxonomiesResponse = {
  tags: string[];
  genres: string[];
  collections: string[];
  publishers: string[];
};

export type FacetStatsResponse = {
  category_counts: Record<string, number>;
  expression_kind_counts?: Record<string, number>;
  format_counts: Record<string, number>;
  status_counts: Record<string, number>;
  collection_counts: Record<string, number>;
  tag_counts: Record<string, number>;
  location_counts?: Record<string, number>;
  genre_counts: Record<string, number>;
  publisher_counts: Record<string, number>;
  lod_counts?: Record<string, number>;
  borrowed_count?: number;
};

/** Community-contributed cover or supplementary image attached to a Manifestation (F3). */
export type ManifestationImage = {
  id: number;
  url: string;
  label: string;
  source?: string | null;
  added_at: string | null;
};

/** Monthly anonymized popularity bucket for a Manifestation (F3). */
export type ManifestationPopularityBucket = {
  month: string;
  added_count: number;
  completed_count: number;
};

/** Anonymized reading statistics and popularity timeline for a Manifestation (F3). */
export type ManifestationStats = {
  manifestation_id: number;
  total_items: number;
  reader_count: number;
  completed_count: number;
  avg_reading_days: number | null;
  avg_session_minutes: number | null;
  popularity_over_time: ManifestationPopularityBucket[];
};

export type { BoardgameMechanic } from "./boardgame";

/** Enriched target entity details returned with escalation requests. */
export interface EscalationTargetEntity {
  id: number;
  title: string;
  type: "Work" | "Expression" | "Manifestation" | "Item";
  current_state: string;
}

export interface EscalationNewMediaTypePayload {
  proposed_category: string;
  proposed_format: string;
  parent_frbr_class: "F1_Work" | "F16_Container_Work";
  sample_identifier_or_url?: string | null;
  suggested_properties?: string[] | null;
  rationale: string;
}

/** Custodian metadata escalation request */
export interface EscalationRequest {
  id: number;
  user_id: string;
  user_display_name?: string;
  user_username?: string | null;
  user_avatar_url?: string | null;
  work_id?: number | null;
  expression_id?: number | null;
  manifestation_id?: number | null;
  item_id?: number | null;
  target_type?: string | null;
  target_entity?: EscalationTargetEntity | null;
  field_name: string;
  current_value?: string | null;
  suggested_value: string;
  note?: string | null;
  request_type?: "correction" | "deletion" | "change_type" | "new_media_type";
  payload?: EscalationNewMediaTypePayload | null;
  status: "pending" | "accepted" | "rejected" | "duplicate";
  resolved_by?: string | null;
  resolver_display_name?: string | null;
  resolved_at?: string | null;
  resolution_note?: string | null;
  created_at: string;
  updated_at: string;
}

/**
 * A wishlist entry representing a user's intent toward a Conceptual Work (F1),
 * optionally bound to a specific Expression (F2) and/or Manifestation (F3).
 * Managed through the dedicated /api/wishlist endpoint.
 */
export interface WishlistItem {
  id: number;
  work_id: number;
  expression_id: number | null;
  manifestation_id: number | null;
  owner_id: string;
  status: ProgressStatus;
  collection_status: "wish_list";
  is_hidden: boolean;
  title: string | null;
  authors: string[];
  isbn: string | null;
  publisher: string | null;
  cover_url: string | null;
  cover_status: string | null;
  content_type: string | null;
  work_type: string | null;
  medium_type: string | null;
  is_owner: boolean;
  tags: string[];
  added_at: string;
  updated_at: string;
  expression?: Pick<Expression, "id" | "content_type" | "language" | "kind">;
  work?: Pick<Work, "id" | "title" | "authors" | "meta" | "container_work_id">;
  manifestation_meta?: Record<string, unknown>;
}

/** DTO for creating a new wishlist entry. */
export interface WishlistCreateDTO {
  work_id: number;
  expression_id?: number | null;
  manifestation_id?: number | null;
  status?: ProgressStatus;
  is_hidden?: boolean;
}

/** DTO for updating an existing wishlist entry. */
export interface WishlistUpdateDTO {
  expression_id?: number | null;
  manifestation_id?: number | null;
  status?: ProgressStatus;
  is_hidden?: boolean;
}

// ---------------------------------------------------------------------------
// FRBR Relation Management Types
// ---------------------------------------------------------------------------

/** Payload for reassigning an entity's parent in the FRBR hierarchy. */
export interface FrbrReassignPayload {
  entity_type: "expression" | "manifestation" | "item";
  entity_id: number;
  new_parent_id: number;
}

/** Payload for merging two entities at the same FRBR level. */
export interface FrbrMergePayload {
  entity_type: "work" | "expression" | "manifestation";
  source_id: number;
  target_id: number;
}

/** Payload for splitting children from an entity into a new sibling entity. */
export interface FrbrSplitPayload {
  entity_type: "work" | "expression" | "manifestation";
  source_id: number;
  child_ids: number[];
  new_entity_attrs: Record<string, unknown>;
}

export type SemanticLinkEntityType = "work" | "expression" | "manifestation" | "contributor";

export type FormalLodAuthority =
  "dbpedia" | "wikidata" | "viaf" | "musicbrainz" | "discogs" | "geonames" | "wordnet" | "opencollections";

export type SemanticLinkAuthority = FormalLodAuthority | "custom_url";

export interface CreateSemanticLinkPayload {
  entity_type: SemanticLinkEntityType | string;
  entity_id: number;
  authority: SemanticLinkAuthority | string;
  external_uri: string;
  pref_label?: string;
}

/** Linked Open Data external semantic link. */
export interface SemanticLink {
  id: number;
  entity_type: SemanticLinkEntityType | string;
  entity_id: number;
  authority: SemanticLinkAuthority | string;
  external_uri: string;
  pref_label?: string | null;
  confidence: number;
  match_strategy?: string | null;
  attributes?: Record<string, unknown>;
  verified: boolean;
  status?: string;
  created_at?: string | null;
  updated_at?: string | null;
}

/** Response structure for GET /api/manifestations/<id>/semantic-links or GET /api/semantic-links */
export interface SemanticLinksData {
  manifestation_id?: number;
  entity_type?: SemanticLinkEntityType | string;
  entity_id?: number;
  total: number;
  links: SemanticLink[];
  grouped: {
    dbpedia?: SemanticLink[];
    wikidata?: SemanticLink[];
    viaf?: SemanticLink[];
    musicbrainz?: SemanticLink[];
    discogs?: SemanticLink[];
    geonames?: SemanticLink[];
    wordnet?: SemanticLink[];
    opencollections?: SemanticLink[];
    custom_url?: SemanticLink[];
    [authority: string]: SemanticLink[] | undefined;
  };
}

// ---------------------------------------------------------------------------
// Catalog Visual Relation Graph Types (C133)
// ---------------------------------------------------------------------------

export type GraphAnchorEntityType =
  "work" | "expression" | "manifestation" | "item" | "person" | "contributor" | "series";

export type GraphNodeEntityType = GraphAnchorEntityType | "map" | "lod";

export type GraphSearchEntityType =
  "person" | "contributor" | "series" | "work" | "expression" | "manifestation" | "item";

export interface GraphRootSearchResult {
  entity_type: GraphSearchEntityType;
  entity_id: number;
  label: string;
  subtitle?: string | null;
  contributor_type?: string | null;
  work_kind?: string | null;
  issn?: string | null;
  url?: string | null;
}

export type GraphEdgeCategory =
  "frbr" | "series" | "parts_expansions" | "derivatives" | "contributors" | "maps" | "lod";

export interface GraphNode {
  id: string;
  entity_type: GraphNodeEntityType;
  entity_id: number | string;
  contributor_type?: string | null;
  label: string;
  subtitle?: string | null;
  work_kind?: string | null;
  issn?: string | null;
  visibility?: string | null;
  authority?: string | null;
  external_uri?: string | null;
  url?: string | null;
  hop: number;
  is_anchor: boolean;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  relation: string;
  category: GraphEdgeCategory;
  label: string;
}

export interface GraphAnchor {
  entity_type: GraphAnchorEntityType;
  entity_id: number;
  node_id: string;
}

export interface CatalogGraphData {
  anchor: GraphAnchor | null;
  mode?: "neighborhood" | "library";
  nodes: GraphNode[];
  edges: GraphEdge[];
  meta: {
    depth: number;
    requested_depth: number;
    max_nodes: number;
    max_edges?: number;
    node_count: number;
    edge_count: number;
    truncated: boolean;
    truncated_reason?: "node_cap" | "edge_cap" | "both" | null;
  };
}
