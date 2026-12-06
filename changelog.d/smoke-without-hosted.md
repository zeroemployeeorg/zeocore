bump: patch
The post-publish smoke test no longer imports `zeo_core.integrations.hosted`, so a later release can remove that package without failing its own smoke test.
