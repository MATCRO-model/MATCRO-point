# Publishing checklist

Decisions for the MATCRO team (not for this repository alone):

1. **MATCRO statements.** The generator matches about 20 single MATCRO statements
   (`scripts/prepublish_check.py --matcro-src ...` lists them). If these may not
   be public, replace each anchor by the SHA256 of its whitespace-free text and
   a descriptive name; error messages then name the anchor instead of quoting it.
2. **Licence** of this repository (MIT is used so far, as in MATCRO-runcheck) and
   of MATCRO itself.
3. **CI access.** For the build tests in `.github/workflows/tests.yml`, an
   organization admin adds a read-only deploy key to the MATCRO source
   repository and stores its private key as the secret `MATCRO_DEPLOY_KEY` here.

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
