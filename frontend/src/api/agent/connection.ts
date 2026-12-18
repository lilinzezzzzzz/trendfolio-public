import { queryOptions } from '@tanstack/react-query';

import { requestJSON } from '@/api/client';
import type { components } from '@/types/api.generated';
import { agentKeys } from './cache';

export type AgentConnection = components['schemas']['AgentConnection'];
type AgentSelection = components['schemas']['AgentSelection'];

export const agentConnection = queryOptions({
  queryKey: agentKeys.connection,
  queryFn: ({ signal }) => requestJSON<AgentConnection>('/api/v1/agent/connection', { signal }),
});

export const saveAgentSelection = (harness: AgentSelection['harness']) =>
  requestJSON<AgentConnection>('/api/v1/agent/connection', {
    method: 'PUT',
    body: { harness },
  });
