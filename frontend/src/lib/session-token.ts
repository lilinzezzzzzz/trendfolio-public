const sessionTokenKey = 'trendfolio-token';

export function readSessionToken(): string {
  try {
    return sessionStorage.getItem(sessionTokenKey) ?? '';
  } catch {
    return '';
  }
}

// 写入失败交给设置页反馈，不能将失败的存储操作报告为成功。
export function saveSessionToken(token: string): void {
  if (token) sessionStorage.setItem(sessionTokenKey, token);
  else sessionStorage.removeItem(sessionTokenKey);
}
