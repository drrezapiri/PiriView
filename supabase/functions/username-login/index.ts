// The public client supplies a publishable key. Only this server reads the private
// profile-to-email mapping; never return that mapping to the caller.
import { withSupabase } from "npm:@supabase/server@1.10.0";
import { createClient } from "npm:@supabase/supabase-js@2.120.0";

const failure = () => Response.json(
  { error: "Incorrect username/email or password." },
  { status: 401, headers: { "Cache-Control": "no-store" } },
);

export default {
  fetch: withSupabase({ auth: "publishable" }, async (request, ctx) => {
    if (request.method !== "POST") return failure();
    let input: { username?: unknown; password?: unknown };
    try {
      input = await request.json();
    } catch {
      return failure();
    }
    if (!input || typeof input !== "object") return failure();
    const username = typeof input.username === "string" ? input.username.trim() : "";
    const password = input.password;
    if (!username || username.length > 64 || username.includes("@") ||
        typeof password !== "string" || !password || password.length > 1024) return failure();

    try {
      const { data: userId, error } = await ctx.supabaseAdmin
        .rpc("find_login_user", { candidate: username });
      if (error) return failure();
      const { data: account, error: userError } = userId
        ? await ctx.supabaseAdmin.auth.admin.getUserById(userId)
        : { data: null, error: null };

      // Supabase Auth applies its normal password checks and rate limits.
      const keys = JSON.parse(Deno.env.get("SUPABASE_PUBLISHABLE_KEYS") ?? "{}");
      const publishable = keys.default;
      if (!publishable) return failure();
      const auth = createClient(Deno.env.get("SUPABASE_URL")!, publishable,
        { auth: { persistSession: false, autoRefreshToken: false } });
      const { data, error: passwordError } = await auth.auth.signInWithPassword({
        email: account?.user?.email ?? "invalid-piriview-login@example.invalid", password,
      });
      if (!userId || userError || passwordError || !data.session ||
          !data.user?.email_confirmed_at) return failure();
      return Response.json({
        access_token: data.session.access_token,
        refresh_token: data.session.refresh_token,
      }, { headers: { "Cache-Control": "no-store" } });
    } catch {
      return failure();
    }
  }),
};
