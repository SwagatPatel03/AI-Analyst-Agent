import api from './api';

export interface AgentResponse {
  query: string;
  tool_call?: {
    name: 'calculate_ratio' | 'compare_periods' | 'detect_outliers' | 'rank_segments' | 'create_chart' | 'summarize_trends';
    arguments: Record<string, unknown>;
  };
  result?: unknown;
  explanation?: string;
  success: boolean;
  attempts?: number;
  error?: string;
}

const agentService = {
  async analyzeWithAgent(reportId: number, query: string): Promise<AgentResponse> {
    const response = await api.post(`/chatbot/agent/analyze/${reportId}`, { query });
    return response.data;
  }
};

export { agentService };
export default agentService;
