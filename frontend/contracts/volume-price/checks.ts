// 校验器只检查原值，不转换、重排或丢弃证据扩展字段。
export type Check<T> = (value: unknown, path: string) => asserts value is T;
export type Checked<C> = C extends Check<infer T> ? T : never;

export function checkValue<T>(value: unknown, path: string, check: Check<T>): asserts value is T {
  check(value, path);
}

type Checks = Record<string, Check<unknown>>;
type OptionalKeys<C extends Checks> = {
  [K in keyof C]: undefined extends Checked<C[K]> ? K : never;
}[keyof C];
type CheckedFields<C extends Checks> = {
  [K in Exclude<keyof C, OptionalKeys<C>>]: Checked<C[K]>;
} & {
  [K in OptionalKeys<C>]?: Checked<C[K]>;
};

export class ReportValidationError extends Error {}

export function invalid(path: string, expected: string): never {
  throw new ReportValidationError(`${path} 须为${expected}。`);
}

export function record(value: unknown, path: string): asserts value is Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) invalid(path, '对象');
}

export function fields<C extends Checks>(checks: C): Check<CheckedFields<C>> {
  return (value, path) => {
    record(value, path);
    for (const [key, check] of Object.entries(checks)) {
      checkValue(value[key], `${path}.${key}`, check);
    }
  };
}

export function entries<T>(check: Check<T>): Check<Record<string, T>> {
  return (value, path) => {
    record(value, path);
    for (const [key, item] of Object.entries(value)) check(item, `${path}.${key}`);
  };
}

export function list<T>(check: Check<T>): Check<T[]> {
  return (value, path) => {
    if (!Array.isArray(value)) invalid(path, '列表');
    value.forEach((item, index) => check(item, `${path}[${index}]`));
  };
}

export function optional<T>(check: Check<T>): Check<T | undefined> {
  return (value, path) => {
    if (value !== undefined) check(value, path);
  };
}

export function nullable<T>(check: Check<T>): Check<T | null> {
  return (value, path) => {
    if (value !== null) check(value, path);
  };
}

export function choice<T extends string>(...values: T[]): Check<T> {
  return (value, path) => {
    if (typeof value !== 'string' || !values.some((item) => item === value))
      invalid(path, values.join('、'));
  };
}

export const text: Check<string> = (value, path) => {
  if (typeof value !== 'string') invalid(path, '文本');
};
export const requiredText: Check<string> = (value, path) => {
  if (typeof value !== 'string' || !value.trim()) invalid(path, '非空文本');
};
export const number: Check<number> = (value, path) => {
  if (!Number.isFinite(value)) invalid(path, '有限数值');
};
export const flag: Check<boolean> = (value, path) => {
  if (typeof value !== 'boolean') invalid(path, '布尔值');
};
