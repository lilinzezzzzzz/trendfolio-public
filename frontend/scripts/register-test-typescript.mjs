import { registerHooks } from 'node:module';

registerHooks({
  resolve(specifier, context, next) {
    if (specifier.startsWith('@/'))
      return next(new URL(`../src/${specifier.slice(2)}.ts`, import.meta.url).href, context);
    if (
      context.parentURL?.endsWith('.ts') &&
      specifier.startsWith('.') &&
      !specifier.endsWith('.ts')
    ) {
      return next(`${specifier}.ts`, context);
    }
    return next(specifier, context);
  },
});
