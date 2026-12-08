"use strict";

const todosPath = "/api/todos";
const form = document.getElementById("add-todo");
const titleField = document.getElementById("todo-title");
const addButton = form.querySelector("button");
const statusMessage = document.getElementById("status");
const incompleteCount = document.getElementById("incomplete-count");
const empty = document.getElementById("empty");
const list = document.getElementById("todos");
const rowTemplate = document.getElementById("todo-row");
const savedTodos = new Map();

class TodoValidationError extends Error {}

function report(message, isError = false) {
  statusMessage.textContent = message;
  statusMessage.classList.toggle("error", isError);
}

function renderIncompleteCount() {
  let count = 0;
  for (const todo of savedTodos.values()) {
    if (!todo.completed) count += 1;
  }
  incompleteCount.textContent = `Incomplete todos: ${count}`;
}

async function request(path, method = "GET", data) {
  const options = { method };
  if (data !== undefined) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(data);
  }
  const response = await fetch(path, options);
  if (response.status === 400) {
    const { error } = await response.json();
    if (typeof error === "string" && error) throw new TodoValidationError(error);
  }
  if (!response.ok) throw new Error("Todo request failed");
  return response.json();
}

function appendTodo(todo) {
  const row = rowTemplate.content.firstElementChild.cloneNode(true);
  const title = row.querySelector(".todo-title");
  const checkbox = row.querySelector("input");
  const deleteButton = row.querySelector("button");
  const path = `${todosPath}/${todo.id}`;
  let pending = false;

  title.textContent = todo.title;
  checkbox.checked = todo.completed;
  deleteButton.setAttribute("aria-label", `Delete ${todo.title}`);

  function setPending(value) {
    pending = value;
    checkbox.setAttribute("aria-disabled", String(value));
    deleteButton.setAttribute("aria-disabled", String(value));
  }

  checkbox.addEventListener("click", async (event) => {
    // Keep the native checkbox in its saved state until the write succeeds.
    event.preventDefault();
    if (pending) return;
    setPending(true);
    try {
      const updated = await request(path, "PATCH", { completed: !todo.completed });
      todo.completed = updated.completed;
      checkbox.checked = todo.completed;
      renderIncompleteCount();
      report(todo.completed ? "Todo completed." : "Todo marked incomplete.");
    } catch {
      report("Could not change completion. Try again.", true);
    } finally {
      setPending(false);
    }
  });

  deleteButton.addEventListener("click", async () => {
    if (pending) return;
    setPending(true);
    try {
      await request(path, "DELETE");
      if (row.contains(document.activeElement)) {
        const neighbor = row.nextElementSibling || row.previousElementSibling;
        (neighbor?.querySelector("input") || titleField).focus();
      }
      row.remove();
      savedTodos.delete(todo.id);
      renderIncompleteCount();
      empty.hidden = list.childElementCount > 0;
      report("Todo deleted.");
    } catch {
      report("Could not delete the todo. Try again.", true);
    } finally {
      setPending(false);
    }
  });

  list.append(row);
  savedTodos.set(todo.id, todo);
  empty.hidden = true;
}

titleField.addEventListener("input", () => {
  titleField.removeAttribute("aria-invalid");
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (addButton.getAttribute("aria-disabled") === "true") return;
  const title = titleField.value;

  addButton.setAttribute("aria-disabled", "true");
  titleField.readOnly = true;
  try {
    appendTodo(await request(todosPath, "POST", { title }));
    renderIncompleteCount();
    titleField.value = "";
    report("Todo added.");
  } catch (error) {
    if (error instanceof TodoValidationError) {
      titleField.setAttribute("aria-invalid", "true");
      report(error.message, true);
      titleField.focus();
    } else {
      report("Could not add the todo. Try again.", true);
    }
  } finally {
    titleField.readOnly = false;
    addButton.setAttribute("aria-disabled", "false");
  }
});

async function loadTodos() {
  try {
    const { todos } = await request(todosPath);
    todos.forEach(appendTodo);
    renderIncompleteCount();
    incompleteCount.hidden = false;
    empty.hidden = todos.length > 0;
    report("");
    addButton.setAttribute("aria-disabled", "false");
  } catch {
    report("Could not load todos. Reload the page to try again.", true);
  }
}

loadTodos();
