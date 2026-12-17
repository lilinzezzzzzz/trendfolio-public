import type { components } from '@/types/api.generated';

export type Trend = components['schemas']['TrendAnalysis'];
export type SyncRun = components['schemas']['SyncRunOutput'];
export type KeyLevel = components['schemas']['KeyLevel'];
export type ResearchSnapshot = components['schemas']['ResearchSnapshot'];
export type ResearchTarget = components['schemas']['ResearchTargetOutput'];
export type MaterialInventory = components['schemas']['MaterialInventory'];
export type MaterialStatus = components['schemas']['MaterialStatus'];

export type StrategyParameters = ResearchSnapshot['trend']['strategy_parameters'];
export type StrategySummary = components['schemas']['StrategySummary'];
export type StrategyDetail = components['schemas']['StrategyDetail'];
export type TrendForecast = components['schemas']['TrendForecast'];
export type Health = components['schemas']['HealthResponse'];
export type ResearchTargetInput = components['schemas']['ResearchTargetInput'];
export type ResearchTargetResult = components['schemas']['ResearchTargetResult'];
export type ResearchTargetRemoval = components['schemas']['ResearchTargetRemoval'];

export type MaterialUpdateResult = components['schemas']['MaterialPreparation'];
