/** Shared voice / realtime contracts for the SuperAspen SPA. All shapes mirror backend/app/routers/voice.py. */
export type AccessRole = 'owner' | 'member';

export interface VoiceCapabilities {
  enabled: boolean; asr: string; tts: string; clone: string;
  asr_model: string; tts_model: string;
  asr_available: boolean; tts_available: boolean; clone_available: boolean;
  realtime_available: boolean; ffmpeg_available: boolean;
  retention_days: number; max_capture_seconds: number; ticket_ttl_seconds: number; fake_only: boolean;
}
export interface RealtimeTicket { ticket: string; expires_in: number; meeting_id: string; access_role: AccessRole; }

export interface MeetingMember {
  id?: string; user_id: string; name: string; email?: string; role: AccessRole | string;
  joined_at?: string; removed_at?: string | null; online?: boolean; already_member?: boolean;
}
export interface MeetingMembers {
  owner: { user_id: string; name: string; email?: string; role: 'owner' };
  items: MeetingMember[]; removed: MeetingMember[]; online: string[];
}

export type ProfileStatus = 'ready' | 'revoked' | 'failed' | 'deleted';
export interface VoiceProfileSummary {
  id: string; name: string; status: ProfileStatus; active_version_id?: string | null;
  version_count?: number; authorized?: boolean; revoked_at?: string | null; created_at?: string;
}
export interface VoiceProfileVersion {
  id: string; version: number; status: string; provider?: string; model?: string;
  sample_mime?: string; sample_size?: number; sample_duration_ms?: number;
  failure_reason?: string | null; created_at?: string; ready_at?: string | null;
  retryable?: boolean; sample_url?: string | null;
}
export interface VoiceProfile extends VoiceProfileSummary { versions: VoiceProfileVersion[]; }

export interface VoiceBinding {
  id: string; scope: 'copy' | 'template'; target_id: string; role_id: string;
  profile_id: string; profile_name?: string; version_id?: string; version?: number;
  authorized?: boolean; provider?: string; model?: string;
}

export interface SpeechAsset {
  id: string; turn_id?: string; kind?: string; is_voiceprint?: boolean;
  voice_profile_version_id?: string | null; voice_version_id?: string | null;
  content_hash?: string; source?: string; provider?: string; model?: string;
  mime?: string; size?: number; duration_ms?: number;
  url?: string; status?: string; error_code?: string | null; created_at?: string;
}

export interface PlaybackRange { start_ms: number; end_ms: number; }
/** Request body accepted by POST /meetings/{id}/turns/{tid}/voice-playback. Ranges are object shaped. */
export interface VoicePlaybackReport {
  asset_id?: string; played_ranges: PlaybackRange[];
  interrupted?: boolean; status?: 'playing' | 'interrupted' | 'finished';
}
export interface VoicePlaybackResult {
  turn_id?: string; asset_id?: string; status?: string;
  played_ranges?: [number, number][]; merged_ranges?: [number, number][];
  finished?: boolean; played_ms?: number; duplicate?: boolean;
}

/** A persisted meeting event. Persisted events use `type`; some responses nest this as `event`. */
export interface MeetingEvent {
  id: string; seq?: number; type: string; actor?: string; actor_name?: string;
  content?: string | null; payload?: Record<string, any> | null;
  turn_id?: string | null; created_at?: string;
}
export interface MeetingTurn {
  id: string; turn_no?: number; actor: string; kind?: string; text: string;
  duration_ms?: number; status?: string; is_interruption?: boolean;
  played_ranges?: [number, number][]; meta?: Record<string, any> | null;
  is_player?: boolean; created_at?: string;
}
export interface RealtimeSnapshot {
  type: 'room.snapshot'; resync_required?: boolean; cursor: number;
  meeting_id?: string; owners?: string[]; title?: string; status?: string; stage?: number;
  participants?: any[]; player_role?: any; events?: MeetingEvent[]; turns?: MeetingTurn[];
  members?: MeetingMember[]; online?: string[];
}

/** One realtime frame from the server. */
export interface RoomFrame {
  type: 'frame'; cursor?: number; kind?: string; event_id?: string;
  event?: MeetingEvent; turn?: MeetingTurn; [k: string]: any;
}
export interface TranscriptPartial { type: 'transcript.partial'; capture_id: string; segment_index?: number; revision?: number; text: string; speaker_id?: string; speaker_name?: string; }
export interface TranscriptFinal { type: 'transcript.final'; capture_id: string; segment_index?: number; text: string; turn_id?: string; event_id?: string; speaker_id?: string; speaker_name?: string; empty?: boolean; }
export interface CaptureStarted { type: 'capture.started'; capture_id: string; sample_rate?: number; channels?: number; encoding?: string; }
export interface CaptureError { type: 'transcript.error' | 'capture.error' | 'error'; code?: string; message?: string; capture_id?: string; }
export interface VoiceReadyPayload { asset_id?: string; turn_id?: string; turn_no?: number; status?: string; duration_ms?: number; is_voiceprint?: boolean; reason?: string; code?: string; }

export const WS_FALLBACK_MSG: Record<string, string> = {
  ticket_expired: '实时连接凭据已过期，正在重连…', ticket_invalid: '实时连接凭据无效，请稍后重试', ticket_used: '实时连接凭据已被使用，正在重连…',
  meeting_not_running: '会议尚未开始或已结束', forbidden: '你无权进入这场会议', not_found: '会议不存在或你已被移出',
  audio_too_large: '这段语音太长了，请分成几次说', empty_audio: '没有识别到语音，请靠近麦克风再试一次', no_speech: '没有识别到语音，请靠近麦克风再试一次',
  provider_unavailable: '语音识别服务暂时不可用，请稍后重试或使用文字', realtime_unavailable: '实时语音服务暂时不可用，请稍后重试',
  capture_in_progress: '上一段语音还在处理中，请稍候', no_active_capture: '当前没有正在进行的录音', capture_too_long: '单次语音发言过长，已停止',
  invalid_audio: '没有采集到有效音频，请重试或改用文字', session_running: '会议状态已变化，请刷新', voice_disabled: '语音能力未启用',
};
export function wsMessage(code?: string, message?: string, fallback = '语音服务出现问题，请稍后重试') { return (code && WS_FALLBACK_MSG[code]) || message || fallback; }
