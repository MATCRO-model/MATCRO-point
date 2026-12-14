# Publishing checklist

Decisions for the MATCRO team (not for this repository alone):

1. **MATCRO statements.** The generator matches about 20 single MATCRO statements
   (`scripts/prepublish_check.py --matcro-src ...` lists them). If these may not
   be public, replace each anchor by the SHA256 of its whitespace-free text and
   a descriptive name; error messages then name the anchor instead of quoting it.
2. **Licence** of this repository (MIT is used so far, as in MATCRO-runcheck) and
   of MATCRO itself.
3. **CI access.** The build tests in `.github/workflows/tests.yml` and the
   hourly `matcro-watch` workflow read the MATCRO source repository with one of
   two secrets of this repository: `MATCRO_TOKEN`, a fine-grained personal
   access token with read-only *Contents* access to that repository only (any
   member with read access can create it; the organization may have to approve
   it), or `MATCRO_DEPLOY_KEY`, the private half of a read-only deploy key that a
   MATCRO admin adds there. Optional variables: `MATCRO_REPOSITORY`,
   `MATCRO_REF`, `MATCRO_WATCH_MENTION`. Secrets are not given to pull requests
   from forks. GitHub pauses scheduled workflows of a public repository after
   60 days without activity; re-enable `matcro-watch` in the Actions tab then.

Steps:

1. Put private words (user names, host names, internal project names) in the
   git-ignored `.prepublish-deny.txt`, then run
   `python scripts/prepublish_check.py --matcro-src <MATCRO checkout>` until only
   agreed findings remain.
2. Publish without the local history: on a new orphan branch, commit the current
   tree once, and push only that branch to the new remote. Keep the local
   history on its original branch; do not push it.

   ```bash
   git checkout --orphan public      # keeps the current files staged
   git add -A && git commit -m "MATCRO-point 0.1.0"
   git remote add origin git@github.com:MATCRO-model/MATCRO-point.git
   git push -u origin public:main
   ```
3. Check the first CI run, and the rendered README and docs on GitHub.
