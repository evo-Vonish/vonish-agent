/**
 * @fileoverview Screenshot retrieval route.
 *
 * GET /api/screenshot/:ref
 *
 * Screenshots are stored on disk and exposed by opaque screenshot_ref. This
 * route returns the binary image so the frontend can render browser state.
 */

import type { FastifyInstance, FastifyPluginOptions } from 'fastify';

export default async function screenshotRoutes(
  fastify: FastifyInstance,
  _opts: FastifyPluginOptions,
): Promise<void> {
  fastify.get<{
    Params: { ref: string };
  }>('/api/screenshot/:ref', async (request, reply) => {
    const { ref } = request.params;
    const screenshotStore = (fastify as any).screenshotStore;
    const resultStore = (fastify as any).resultStore;

    if (!ref) {
      reply.status(400);
      return {
        success: false,
        error_code: 'INVALID_PARAMETER',
        error_message: 'Parameter "ref" is required',
      };
    }

    try {
      let image: Buffer | null = null;

      if (screenshotStore?.getScreenshot) {
        try {
          image = await screenshotStore.getScreenshot(ref);
        } catch {
          image = null;
        }
      }

      if (!image && resultStore?.get) {
        image = await resultStore.get(ref);
      }

      if (!image) {
        reply.status(404);
        return {
          success: false,
          error_code: 'SCREENSHOT_NOT_FOUND',
          error_message: `Screenshot "${ref}" not found`,
        };
      }

      reply
        .type('image/jpeg')
        .header('Cache-Control', 'public, max-age=300')
        .send(image);
      return reply;
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      reply.status(500);
      return {
        success: false,
        error_code: 'SCREENSHOT_READ_ERROR',
        error_message: `Failed to read screenshot: ${message}`,
      };
    }
  });
}
