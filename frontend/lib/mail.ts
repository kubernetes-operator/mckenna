export const campaignStatusLabel: Record<string, string> = {
  pending_approval: "승인 대기", approved: "승인됨", queued: "대기열", sending: "발송 중",
  completed: "완료", partial: "일부 실패", canceled: "취소",
};

export const outboxStatusLabel: Record<string, string> = {
  queued: "대기", sending: "전송 중", accepted: "릴레이 수락", failed: "실패", unknown: "결과 불명",
  suppressed: "수신 거부", bounced: "반송",
};

const ORDER = ["accepted", "queued", "sending", "failed", "unknown", "suppressed", "bounced"];

export function summarizeCounts(by: Record<string, number>): string {
  return ORDER.filter((k) => by[k]).map((k) => `${outboxStatusLabel[k]} ${by[k]}`).join(" · ");
}

export const consentLabel: Record<string, string> = {
  pending: "동의 대기", subscribed: "구독", unsubscribed: "수신 해지",
};

export function formatAge(seconds: number): string {
  if (seconds < 60) return `${seconds}초`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}분`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}시간`;
  return `${Math.floor(seconds / 86400)}일`;
}
