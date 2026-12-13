import type { Language, LanguagePreference } from '../i18n';
import type {
  ArtStylePreset,
  BuiltinElement,
  FontOption,
  ImageGenSettings,
  LiveryTemplateMeta,
  LiveProposal,
  PersonalAssetItem,
  PlacementScoreReport,
  ProjectV3,
  SmartSelectionResult,
  VehicleMeta,
} from '../types';

declare global {
  interface Window {
    __TAURI_INTERNALS__?: {
      invoke: (cmd: string, args?: Record<string, unknown>) => Promise<unknown>;
    };
  }
}

let cachedBaseUrl: string | null = null;

export async function resolveEngineBaseUrl(): Promise<string> {
  if (cachedBaseUrl !== null) return cachedBaseUrl;
  const params = new URLSearchParams(window.location.search);
  const queryEngine = params.get('engine');
  if (queryEngine) {
    cachedBaseUrl = queryEngine.replace(/\/$/, '');
    return cachedBaseUrl;
  }
  if (window.__TAURI_INTERNALS__?.invoke) {
    for (let attempt = 0; attempt < 25; attempt++) {
      try {
        const url = (await window.__TAURI_INTERNALS__.invoke('get_engine_url')) as string | null;
        if (url) {
          cachedBaseUrl = url.replace(/\/$/, '');
          return cachedBaseUrl;
        }
      } catch {
        // Fallback below
      }
      await new Promise((r) => setTimeout(r, 120));
    }
  }
  // Same-origin when served directly by engine_server.py (--web), or VITE_ENGINE_URL in dev
  const envUrl = (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_ENGINE_URL;
  cachedBaseUrl = envUrl ? envUrl.replace(/\/$/, '') : '';
  return cachedBaseUrl;
}

export function engineUrl(path: string): string {
  const base = cachedBaseUrl ?? '';
  return `${base}${path}`;
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const base = await resolveEngineBaseUrl();
  const res = await fetch(`${base}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers ?? {}),
    },
  });
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data?.error || `HTTP ${res.status}`);
  }
  return data as T;
}

export interface BootstrapResponse {
  version: string;
  session_id: string;
  revision: string;
  language: Language;
  language_preference: LanguagePreference;
  game_path: string;
  personal_assets_dir: string;
  personal_assets: PersonalAssetItem[];
  fonts: FontOption[];
  builtin_elements: BuiltinElement[];
  livery_templates: LiveryTemplateMeta[];
  art_style_presets: ArtStylePreset[];
  prepared_vehicles: { name: string; name_en?: string; path: string }[];
  bundle_dir: string | null;
  project: ProjectV3;
  vehicle_meta: VehicleMeta;
  pending_proposal: LiveProposal | null;
}

export interface ModelConnection {
  protocol: 'chat_completions' | 'responses' | 'anthropic' | 'anthropic_bearer';
  base_url: string;
  model: string;
  has_api_key: boolean;
}

export type ModelConnectionDraft = Omit<ModelConnection, 'has_api_key'> & { api_key?: string };

async function agentRequest<T>(action: string, body?: unknown): Promise<T> {
  const base = await resolveEngineBaseUrl();
  const endpoint = new URL(`${base}/api/agent/${action}`, window.location.href);
  if (!['http:', 'https:'].includes(endpoint.protocol) || !['localhost', '127.0.0.1', '[::1]'].includes(endpoint.hostname)) {
    throw new Error('请在本机工作台中使用自定义模型。');
  }
  return requestJson<T>(`/api/agent/${action}`, {
    ...(body === undefined ? {} : { method: 'POST', body: JSON.stringify(body) }),
    redirect: 'error', cache: 'no-store',
  });
}

export const importBatchSize = 100;
const imageExtensions = ['png', 'webp', 'jpg', 'jpeg', 'tga', 'bmp', 'dds'];
export const imagePatterns = imageExtensions.map(ext => '*.' + ext).join(' ');
export const isImageFile = (file: File) => imageExtensions.some(ext => file.name.toLowerCase().endsWith('.' + ext));

interface RefineOptions {
  asset_id: string;
  alpha_mode: 'keep' | 'opaque' | 'invert';
  remove_bg: boolean;
  bg_tolerance: number;
  bg_feather: number;
  bg_mode: 'auto' | 'white' | 'black' | 'custom';
  bg_color?: string;
  auto_trim: boolean;
  outline_width: number;
  outline_color: string;
}

interface ImportBatch {
  assets: { id: string; name: string; width: number; height: number }[];
  count: number;
  total: number;
  remaining: string[];
  failures: { path: string; reason: string }[];
  project: ProjectV3;
  revision: string;
  personal_assets_dir: string;
  personal_assets: PersonalAssetItem[];
}

export const api = {
  bootstrap: () => requestJson<BootstrapResponse>('/api/bootstrap', { signal: AbortSignal.timeout(30000) }),

  modelSettings: () => agentRequest<ModelConnection>('settings'),
  saveModelSettings: (draft: ModelConnectionDraft) => agentRequest<ModelConnection>('settings', draft),
  testModelSettings: (draft: ModelConnectionDraft) => agentRequest<{ ok: true }>('test', draft),
  requestModelProposal: (prompt: string, expected_revision: string) =>
    agentRequest<{ proposal: LiveProposal }>('propose', { prompt, expected_revision }),
  designLivery: (prompt: string, expected_revision: string, asset_id: string, vision: boolean, anchor: boolean) =>
    agentRequest<{ proposal: LiveProposal }>('design', { prompt, expected_revision, asset_id, vision, anchor }),
  designStatus: () => agentRequest<{ job: { id: string; phase: string } | null }>('design'),
  cancelDesign: (id: string) => agentRequest('design/cancel', { id }),

  imageGenSettings: () => requestJson<ImageGenSettings>('/api/image_gen/settings'),
  saveImageGenSettings: (draft: Omit<ImageGenSettings, 'has_api_key'> & { api_key?: string; clear_api_key?: boolean }) =>
    requestJson<ImageGenSettings>('/api/image_gen/settings', { method: 'POST', body: JSON.stringify(draft) }),
  generateLiveryArt: (payload: {
    prompt: string;
    name?: string;
    style_id: string;
    size: string;
    auto_cutout: boolean;
    outline_width: number;
    outline_color: string;
    save_to_personal: boolean;
    category?: string;
  }) =>
    requestJson<{
      asset: { id: string; name: string; width: number; height: number };
      project: ProjectV3;
      revision: string;
      palette: string[];
      personal_assets_dir: string;
      personal_assets: PersonalAssetItem[];
    }>('/api/image_gen/generate', { method: 'POST', body: JSON.stringify(payload) }),

  importAssetMany: (paths: string[], save_to_personal = false, category = '', folder?: string) =>
    requestJson<ImportBatch>('/api/asset/import_many', {
      method: 'POST',
      body: JSON.stringify({ paths, save_to_personal, category, folder, batch_size: importBatchSize }),
    }),

  importAssetFolder: (folder: string, save_to_personal = false) =>
    requestJson<ImportBatch>('/api/asset/import_folder', {
      method: 'POST',
      body: JSON.stringify({ folder, save_to_personal, batch_size: importBatchSize }),
    }),

  listPersonalAssets: (removed = false) =>
    requestJson<{ dir: string; items: PersonalAssetItem[] }>('/api/personal_assets' + (removed ? '?removed=1' : '')),

  saveToPersonalAssets: (payload: { asset_id?: string; path?: string; paths?: string[]; category?: string }) =>
    requestJson<{ dir: string; items: PersonalAssetItem[] }>('/api/personal_assets/save', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  updatePersonalAsset: (action: 'delete' | 'restore' | 'recycle', item: PersonalAssetItem) =>
    requestJson<{ dir: string; items: PersonalAssetItem[] }>(`/api/personal_assets/${action}`, {
      method: 'POST',
      body: JSON.stringify({ rel_path: item.rel_path, path: item.path, confirm: action === 'recycle' }),
    }),

  revealPersonalAsset: (item: PersonalAssetItem) =>
    requestJson<{ ok: true }>('/api/personal_assets/reveal', {
      method: 'POST',
      body: JSON.stringify({ rel_path: item.rel_path, path: item.path }),
    }),

  extractAssetPalette: (asset_id: string) =>
    requestJson<{ palette: string[] }>('/api/asset/palette', {
      method: 'POST',
      body: JSON.stringify({ asset_id }),
    }),

  refineAssetPreview: (payload: RefineOptions & { channel: string }) =>
    requestJson<{ preview_b64: string; width: number; height: number; palette: string[] }>('/api/asset/refine_preview', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  exportAssetDds: (payload: RefineOptions, destination: string) =>
    requestJson<{ path: string; width: number; height: number }>('/api/asset/export_dds', {
      method: 'POST',
      body: JSON.stringify({ ...payload, destination }),
    }),

  refineAssetApply: (payload: RefineOptions & { replace: boolean; save_to_personal: boolean }) =>
    requestJson<{
      asset: { id: string; name: string; width: number; height: number };
      project: ProjectV3;
      revision: string;
      palette: string[];
      personal_assets_dir: string;
      personal_assets: PersonalAssetItem[];
    }>('/api/asset/refine_apply', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  applyLiveryTemplate: (payload: {
    template_id: string;
    primary_color: string;
    secondary_color: string;
    accent_color: string;
    material_mode: string;
    title_text: string;
    number_text: string;
    mirror: boolean;
    preserve_shading: boolean;
    character_asset_id?: string;
    scope?: string | string[];
    replace: boolean;
  }) =>
    requestJson<{
      project: ProjectV3;
      revision: string;
      folder_name: string;
      created_id: string;
    }>('/api/templates/apply', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  recommendCleanPlacement: (payload: {
    view?: string;
    camera?: number[];
    width: number;
    height: number;
    scope?: string | string[];
    top_k?: number;
  }) =>
    requestJson<{
      recommendations: {
        center: [number, number];
        overall_score: number;
        valid: boolean;
        warnings: string[];
      }[];
    }>('/api/placement/recommend', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  fetchGeometryBuffer: async (): Promise<Float32Array> => {
    const base = await resolveEngineBaseUrl();
    const res = await fetch(`${base}/api/model/geometry.bin`);
    if (!res.ok) throw new Error('模型几何加载失败');
    return new Float32Array(await res.arrayBuffer());
  },

  fetchBlocksBuffer: async (): Promise<Int32Array> => {
    const base = await resolveEngineBaseUrl();
    const res = await fetch(`${base}/api/model/blocks.bin`);
    if (!res.ok) throw new Error('表面分块索引加载失败');
    return new Int32Array(await res.arrayBuffer());
  },

  inspectFace: (face: number) =>
    requestJson<{
      paintable: boolean;
      face: number;
      slot?: number;
      part?: string;
      mesh: string;
      panel_id?: number;
      island_id?: number;
      panel_scope?: string;
      island_scope?: string;
      mirror_panel?: string | null;
      uv_coverage?: Record<string, { covered_texels: number; exclusive_texels: number; shared_with_outside_texels: number }>;
      adjacent_count?: number;
    }>('/api/model/face_info', { method: 'POST', body: JSON.stringify({ face }) }),

  smartSelectFace: (face: number) =>
    requestJson<SmartSelectionResult>('/api/model/smart_select', {
      method: 'POST',
      body: JSON.stringify({ face }),
    }),

  fetchScopeMask: (scope_chain: (string | string[])[], include_uv_masks = false) =>
    requestJson<{
      face_count: number;
      protect_shared: boolean;
      face_mask_b64: string;
      protected_uv_masks: Record<string, string>;
    }>('/api/model/scope_mask', {
      method: 'POST',
      body: JSON.stringify({ scope_chain, include_uv_masks }),
    }),

  renderParametric: (kind: 'text' | 'shape', spec: unknown) =>
    requestJson<{ digest: string; width: number; height: number; url: string }>('/api/parametric/render', {
      method: 'POST',
      body: JSON.stringify({ kind, spec }),
    }),

  syncState: (payload: Record<string, unknown>) =>
    requestJson<{ ok: boolean; revision: string }>('/api/project/sync', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  newProject: (vehicle: string, name: string) =>
    requestJson<{ project: ProjectV3; vehicle_meta: VehicleMeta; revision: string }>('/api/project/new', {
      method: 'POST',
      body: JSON.stringify({ vehicle, name }),
    }),

  loadProject: (path: string) =>
    requestJson<{ project: ProjectV3; bundle_dir: string | null; vehicle_meta: VehicleMeta; revision: string }>(
      '/api/project/load',
      { method: 'POST', body: JSON.stringify({ path }) }
    ),

  saveProject: (project: ProjectV3, path?: string | null) =>
    requestJson<{ bundle_dir: string; project: ProjectV3; revision: string }>('/api/project/save', {
      method: 'POST',
      body: JSON.stringify({ project, path }),
    }),

  exportBundleZip: (project: ProjectV3, zip_path: string) =>
    requestJson<{ zip_path: string }>('/api/project/export_bundle_zip', {
      method: 'POST',
      body: JSON.stringify({ project, zip_path }),
    }),

  importAssetPath: (path: string) =>
    requestJson<{ asset: { id: string; name: string; width: number; height: number }; project: ProjectV3 }>(
      '/api/asset/import_path',
      { method: 'POST', body: JSON.stringify({ path }) }
    ),

  uploadAsset: (file: File) =>
    requestJson<{ asset: { id: string; name: string; width: number; height: number }; project: ProjectV3 }>(
      `/api/asset/upload?name=${encodeURIComponent(file.name)}`,
      { method: 'POST', body: file, headers: { 'Content-Type': 'application/octet-stream' } }
    ),

  relinkAsset: (asset_id: string, path: string) =>
    requestJson<{ project: ProjectV3 }>('/api/asset/relink', {
      method: 'POST',
      body: JSON.stringify({ asset_id, path }),
    }),

  nativeDialog: (kind: 'open' | 'save' | 'folder', params: Record<string, unknown> = {}) =>
    requestJson<{ path: string | null }>(`/api/dialog/${kind}`, {
      method: 'POST',
      body: JSON.stringify(params),
    }),

  nativeDialogMany: (params: Record<string, unknown> = {}) =>
    requestJson<{ paths: string[] }>('/api/dialog/open_many', {
      method: 'POST',
      body: JSON.stringify(params),
    }),

  importCommunitySkin: (path: string) =>
    requestJson<{ project: ProjectV3; vehicle_meta: VehicleMeta; revision: string }>('/api/vehicle/import_community', {
      method: 'POST',
      body: JSON.stringify({ path }),
    }),

  scanGameCatalog: (game_dir?: string) =>
    requestJson<{ game_dir: string; vehicles: { id: string; name: string; name_en?: string; type: string; model: string }[] }>(
      '/api/vehicle/scan_game',
      { method: 'POST', body: JSON.stringify({ game_dir }) }
    ),

  prepareGameVehicle: (vehicle_id: string, game_dir?: string) =>
    requestJson<{ project: ProjectV3; vehicle_meta: VehicleMeta; revision: string }>('/api/vehicle/prepare_game', {
      method: 'POST',
      body: JSON.stringify({ vehicle_id, game_dir }),
    }),

  updateSettings: (payload: { language?: LanguagePreference; game_path?: string; personal_assets_dir?: string }) =>
    requestJson<Pick<BootstrapResponse, 'language' | 'language_preference' | 'game_path' | 'personal_assets_dir' | 'personal_assets'>>('/api/settings/update', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  eyedropperSample: (payload: {
    part?: string;
    u?: number;
    v?: number;
    sample_color?: string;
    scope_chain: (string | string[])[];
    tolerance: number;
  }) =>
    requestJson<{
      sampled: { hex: string; rgb: [number, number, number]; part: string; uv: [number, number] } | null;
      stats: { writable_texels: number; matched_texels: number; sample_color: string };
    }>('/api/color/eyedropper', { method: 'POST', body: JSON.stringify(payload) }),

  bakeProof: (project: ProjectV3) =>
    requestJson<{ ok: boolean; parts: string[] }>('/api/bake/proof', {
      method: 'POST',
      body: JSON.stringify({ project }),
    }),

  installHotReload: (project: ProjectV3, install_name?: string, game_dir?: string) =>
    requestJson<{ installed_dir: string; folder_name: string; overwritten: boolean; bake_resolution: string }>(
      '/api/bake/install_hot_reload',
      { method: 'POST', body: JSON.stringify({ project, install_name, game_dir }) }
    ),

  exportPackage: (project: ProjectV3, destination: string, zip_only: boolean, include_showcase: boolean, include_proofs = include_showcase) =>
    requestJson<{ directory?: string; zip_path: string; showcase_html?: string | null }>('/api/bake/export_package', {
      method: 'POST',
      body: JSON.stringify({ project, destination, zip_only, include_showcase, include_proofs }),
    }),

  scorePlacement: (payload: Record<string, unknown>) =>
    requestJson<PlacementScoreReport>('/api/agent/score_placement', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  pollLiveProposal: () =>
    requestJson<{ session_id: string; revision: string; pending_proposal: LiveProposal | null; last_proposal: LiveProposal | null }>(
      '/api/live/poll', { signal: AbortSignal.timeout(10000) }
    ),

  respondLiveProposal: (proposal_id: string, decision: 'accept' | 'reject') =>
    requestJson<{ project: ProjectV3; revision: string }>('/api/live/respond', {
      method: 'POST',
      body: JSON.stringify({ proposal_id, decision }),
    }),

  pushLiveCapture: (png_base64: string) =>
    requestJson<{ ok: boolean }>('/api/live/push_capture', {
      method: 'POST',
      body: JSON.stringify({ png_base64 }),
    }),
};
