// Engine adapters registry
// Exports all engine implementations and a factory function

import { EngineAdapter } from './engine.js';
import type { EngineResponse } from './engine.js';
import { BraveEngine } from './brave.js';
import { BingEngine } from './bing.js';
import { DuckDuckGoEngine } from './duckduckgo.js';
import { WikipediaEngine } from './wikipedia.js';
import { GoogleEngine } from './google.js';
import { loadEngineConfigMap } from '../config.js';

export { EngineAdapter };
export type { EngineResponse };
export { BraveEngine };
export { BingEngine };
export { DuckDuckGoEngine };
export { WikipediaEngine };
export { GoogleEngine };

/**
 * Create a list of all default engine adapters.
 * Used by the orchestrator to initialize available search engines.
 */
export function createDefaultEngines(): EngineAdapter[] {
  const configs = loadEngineConfigMap();
  // NOTE: BingEngine / GoogleEngine adapters are kept (exported above) but are
  // intentionally NOT in the active pool — their scrapers return irrelevant
  // garbage (IMDb/lyrics/Harvard pages for unrelated queries). Brave +
  // DuckDuckGo + Wikipedia are the reliable engines. Re-add Bing/Google here
  // only after their adapters are fixed.
  return [
    new BraveEngine(configs.get('brave')),
    new DuckDuckGoEngine(configs.get('duckduckgo')),
    new WikipediaEngine(configs.get('wikipedia')),
  ];
}
