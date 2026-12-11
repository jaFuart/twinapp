// The inputs have no names, so the browser's real submission contains neither credential.
const loginForm = document.querySelector("form");
let verified = false;
loginForm.addEventListener("submit", async event => {
    if (verified) return;
    event.preventDefault();
    const form = event.currentTarget.elements;
    const value = new TextEncoder().encode(form.username.value + "\n" + form.password.value);
    const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", value));
    const hash = Array.from(digest, byte => byte.toString(16).padStart(2, "0")).join("");
    const query = new URLSearchParams(location.search);
    const registration = query.get("repeat") || query.get("registration");
    const check = async stage => {
        const reply = await fetch("/registration-check", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({run: registration, digest: hash, stage}),
        });
        return reply.ok;
    };
    if (form.confirm_password) {
        const valid = registration && form.password.value.length >= 16 &&
            form.password.value === form.confirm_password.value && await check(query.has("repeat") ? "repeat" : "register");
        document.getElementById("status").textContent = valid ? "Registration verified" : "Registration not verified";
        return;
    }
    const valid = registration ? await check("login") : hash === location.hash.slice(1);
    document.getElementById("status").textContent = valid ? "Login verified" : "Login not verified";
    if (valid && new URLSearchParams(location.search).has("commit")) {
        verified = true;
        loginForm.requestSubmit();
    }
});
