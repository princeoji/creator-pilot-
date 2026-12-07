const form = document.querySelector("#signup");
const status = document.querySelector("#signup-status");

form.addEventListener("submit", async event => {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  status.textContent = "";
  try {
    const response = await fetch("/api/access-requests", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(Object.fromEntries(new FormData(form))),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "The request could not be submitted.");
    status.textContent = "Your request was received. The workspace operator can review it.";
    form.reset();
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
