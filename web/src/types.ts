import type { UiText } from './i18n';

export type BlendMode = 'normal' | 'multiply' | 'screen' | 'overlay' | 'soft_light';
export type NodeKind = 'folder' | 'decal' | 'tile' | 'fill_recolor' | 'text' | 'shape';
export type RecolorMode = 'solid' | 'eyedropper' | 'hsl';
export type MaterialMode = 'inherit' | 'matte' | 'semi_gloss' | 'gloss' | 'metal' | 'pearl';
export type BakeResolution = 'native' | '4k';
export const textureFormats = { tga: 'TGA', dds: 'DDS · RGBA8', dds_dxt5: 'DDS · DXT5' };
export type TextureFormat = keyof typeof textureFormats;
export type StageMode = 'single_3d' | 'split_3d_uv' | 'wipe_compare';
export type ActiveTool =
  | 'select_transform'
  | 'place_pending'
  | 'pick_panel'
  | 'pick_island'
  | 'eyedropper'
  | 'agent_pick';

export interface MaterialSpec {
  mode: MaterialMode;
  smoothness: number;
  metalness: number;
}

export interface ColorSpec {
  mode: RecolorMode;
  target_color: string;
  strength: number;
  preserve_shading: boolean;
  sample_color: string;
  tolerance: number;
  hue_shift: number;
  saturation: number;
  lightness: number;
}

export interface TextSpec {
  text: string;
  vertical: boolean;
  font: string;
  size: number;
  letter_spacing: number;
  line_spacing: number;
  fill: string;
  stroke: string;
  stroke_width: number;
  plate: boolean;
  plate_fill: string;
  plate_gradient: string | null;
  plate_border: string;
  plate_border_width: number;
  plate_radius: number;
  padding: [number, number];
}

export type ShapeKind =
  | 'stripe'
  | 'hazard'
  | 'double_line'
  | 'chevron'
  | 'frame'
  | 'circle'
  | 'roundel'
  | 'star';

export interface ShapeSpec {
  shape: ShapeKind;
  canvas_size: [number, number];
  fill: string;
  fill_end: string | null;
  stroke: string;
  stroke_width: number;
  stripe_pitch: number;
  stripe_ratio: number;
  stripe_angle: number;
  corner_radius: number;
  secondary_gap: number;
  secondary_ratio: number;
}

export interface LayerNode {
  id: string;
  kind: NodeKind;
  name: string;
  visible: boolean;
  solo: boolean;
  locked: boolean;
  opacity: number;
  blend_mode: BlendMode;
  detail_preserve: number;
  scope: string | string[];
  material: MaterialSpec;
  // Folder
  expanded?: boolean;
  children?: LayerNode[];
  // Projected kinds (decal, tile, text, shape)
  view?: string;
  camera?: [number, number, number, number, number, number];
  x?: number;
  y?: number;
  width?: number;
  height?: number | null;
  angle?: number;
  flip_x?: boolean;
  flip_y?: boolean;
  mirror?: boolean;
  crop?: [number, number, number, number];
  feather?: [number, number, number, number];
  normal_falloff?: [number, number];
  // Kind payloads
  asset_id?: string;
  color_spec?: ColorSpec;
  text_spec?: TextSpec;
  shape_spec?: ShapeSpec;
  // Computed during flatten
  effective_opacity?: number;
  scope_chain?: (string | string[])[];
  effective_material?: MaterialSpec;
}

export interface AssetRecord {
  id: string;
  name: string;
  sha256: string | null;
  bundle_path: string | null;
  source_path: string | null;
  width: number;
  height: number;
  missing: boolean;
}

export interface CameraBookmark {
  id: string;
  name: string;
  camera: [number, number, number, number, number, number];
}

export interface GuideLine {
  id: string;
  axis: 'h' | 'v' | 'line';
  position?: number;
  points?: [number, number, number, number];
}

export interface ProjectSnapshot {
  id: string;
  name: string;
  created_at: string;
  nodes: LayerNode[];
}

export interface ProjectV3 {
  format: 'vehicle-studio-3';
  canvas: [number, number];
  name: string;
  install_name: string;
  bake_resolution: BakeResolution;
  texture_format: TextureFormat;
  vehicle: Record<string, unknown> | string;
  assets: Record<string, AssetRecord>;
  groups: Record<string, string[]>;
  active_group: string | null;
  bookmarks: CameraBookmark[];
  guides: GuideLine[];
  snapshots: ProjectSnapshot[];
  nodes: LayerNode[];
}

export interface VehiclePartInfo {
  slot: number;
  name: string;
  filename: string;
  width: number;
  height: number;
  is_replace: boolean;
  is_tiled_cutout: boolean;
  has_normal_map: boolean;
}

export interface VehicleMeta {
  name: string;
  name_en?: string;
  blk_stem: string;
  midline: number;
  community_base?: string | null;
  face_count: number;
  meshes: string[];
  parts: VehiclePartInfo[];
  bbox: { min: [number, number, number]; max: [number, number, number] };
  preset_cameras: Record<string, [number, number, number, number, number, number]>;
}

export interface BuiltinElement {
  id: string;
  name: string;
  category: string;
  path: string;
  is_tile: boolean;
  width: number;
  height: number;
}

export interface PersonalAssetItem {
  id: string;
  name: string;
  filename: string;
  category: string;
  rel_path: string;
  path: string;
  is_tile: boolean;
  width: number;
  height: number;
}

export interface LiveryTemplateMeta {
  id: string;
  name: string;
  name_en: string;
  tag: string;
  tag_en: string;
  description: string;
  description_en: string;
  defaults: {
    primary_color: string;
    secondary_color: string;
    accent_color: string;
    material_mode: MaterialMode;
    title_text: string;
    number_text: string;
    mirror: boolean;
  };
  needs_character: boolean;
}

export interface ArtStylePreset {
  id: string;
  label: string;
  label_en: string;
  hint: string;
  hint_en: string;
  default_size: string;
}

export interface ImageGenSettings {
  protocol: 'openai_images' | 'sd_webui';
  base_url: string;
  model: string;
  has_api_key: boolean;
}

export interface FontOption {
  id: string;
  label: string;
  path: string;
}

export interface LiveProposal {
  design?: {
    vision: boolean;
    fitted: number;
    anchored: number | null;
    selection: { faces: number; panels: number; uv_islands: number; shared_texels: number; covered_texels: number } | null;
    reviews: { summary: string; applied: number; skipped: number }[];
    checks: {
      index: number;
      overall_score: number;
      valid: boolean;
      warnings: string[];
      metrics: {
        focus_visible_ratio: number;
        surface_score?: number;
        layer_overlap_ratio?: number;
        layer_occluded_ratio?: number;
        layer_covering_ratio?: number;
      };
    }[];
  };
  id: string;
  status: string;
  reason: string;
  expected_revision: string;
  operations: Record<string, unknown>[];
  preview_project?: ProjectV3;
  touched_nodes: string[];
  highlight_members: string[];
  message?: string;
}

export interface HistoryEntry {
  id: string;
  label: UiText;
  timestamp: string;
  project: ProjectV3;
  selectedId: string | null;
}

export interface PlacementScoreReport {
  overall_score: number;
  valid: boolean;
  center?: [number, number];
  metrics?: Record<string, unknown>;
  warnings: string[];
  recommendations: string[];
}

export interface SmartSelectionPlan {
  id: string;
  kind:
    | 'existing_group'
    | 'mirror_pair'
    | 'same_side'
    | 'adjacent_expand'
    | 'uv_island'
    | 'whole_mesh'
    | 'single_panel';
  title: string;
  badge: string;
  reason: string;
  scope: string | string[];
  members: string[];
  block_count: number;
  face_count: number;
  suggested_name: string;
  suggested_name_en?: string;
  meta?: Record<string, unknown>;
  can_combo: boolean;
  has_mirror: boolean;
}

export interface SmartSelectionResult {
  paintable: boolean;
  face: number;
  slot?: number;
  part?: string;
  mesh: string;
  direction?: string;
  panel_id?: number;
  island_id?: number;
  panel_scope?: string;
  island_scope?: string;
  mirror_panel?: string | null;
  adjacent_count?: number;
  plans: SmartSelectionPlan[];
}
