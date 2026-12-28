// Capabilities the UI needs that are not part of ProductionApi.
// Each adapter implements them for real (HTTP: existing library endpoints) or
// in memory (demo). Components must check for presence before rendering a
// control: no control is shown for an operation the adapter cannot perform.
// Take preparation is part of the contract (ProductionApi.prepareTakes).
import type { ProductionApi } from './client';

export interface TakesApi {
  /** Copies a video into the project (POST /api/library/upload). */
  uploadTake(session: string, file: File, onProgress?: (percent: number) => void): Promise<void>;
}

export interface DirectorAccessApi {
  /** Revokes the project-scoped AI Director grant (POST /api/library/revoke-session). */
  revokeDirector(session: string): Promise<void>;
  /** Grants the project-scoped AI Director access on every take (POST /api/library/grant-session). */
  grantDirector(session: string, assetIds: string[]): Promise<void>;
}

/** Controls that exist only in the demo adapter, shown in the «Demo» menu. */
export interface DemoControls {
  /** The simulated Director starts the export of confirmed, not yet exported videos. */
  directorExport(session: string): Promise<number>;
  setDirectorConnected(session: string, connected: boolean): void;
  isDirectorConnected(session: string): boolean;
  reset(): void;
}

export type StudioApi = ProductionApi & {
  takes?: TakesApi;
  directorAccess?: DirectorAccessApi;
  demo?: DemoControls;
};
