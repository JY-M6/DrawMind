// 提取自C的PR #11提交9b60452；仅供跨模块HTTP回归，不是生产实现。

  async function patchField(patch) {
    const field = state.review.field;
    if (!field) return;
    const task = (state.document && state.document.task) || {};
    const taskId = task.task_id || state.jobId || "";
    if (!taskId) { setReviewMessage("缺少任务编号，无法保存。", "error"); return; }
    const version = typeof task.result_version === "number" ? task.result_version : 1;
    const body = Object.assign({ result_version: version, field_id: field.field_id, reason: "人工复核" }, patch);

    try {
      const response = await fetch("/api/tasks/" + encodeURIComponent(taskId) + "/fields", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await response.json().catch(function () { return {}; });
      if (response.status === 409) {
        setReviewMessage("该结果已被其他会话修订（当前版本 v" + (data.current_result_version || "?") +
                         "），请重新加载后再提交。", "error");
        return;
      }
      if (response.status === 404) {
        setReviewMessage("服务端尚未提供复核接口（T10），本次修改未保存。", "error");
        return;
      }
      if (!response.ok) throw new Error(data.message || data.error || "保存失败");
      Object.keys(patch).forEach(function (key) { field[key] = patch[key]; });
      if (typeof data.result_version === "number" && state.document && state.document.task) {
        state.document.task.result_version = data.result_version;
      }
      renderFieldList(state.document.fields);
      renderTable(state.document.fields);
      openReview(field);
      setReviewMessage("已保存（result_version " + (data.result_version == null ? version : data.result_version) + "）。", "ok");
    } catch (error) {
      setReviewMessage(error.message || "保存失败，请稍后重试。", "error");
    }
  }

  async function submitRegion() {
    const region = state.region.value;
    if (!region) return;
    const task = (state.document && state.document.task) || {};
    const taskId = task.task_id || state.jobId || "";
    if (!taskId) { setRegionMessage("缺少任务编号，无法提交。", "error"); return; }
    const version = typeof task.result_version === "number" ? task.result_version : 1;
    const body = {
      result_version: version,
      manual_region: {
        polygon: region.polygon,
        image_width: region.image_width,
        image_height: region.image_height,
        note: "原图像素坐标，左上为原点",
      },
      reason: "人工指定区域，待算法再解析",
    };
    try {
      const response = await fetch("/api/tasks/" + encodeURIComponent(taskId) + "/fields", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await response.json().catch(function () { return {}; });
      if (response.status === 409) {
        setRegionMessage("该结果已被其他会话修订（当前版本 v" + (data.current_result_version || "?") +
                         "），请重新加载后再提交。", "error");
        return;
      }
      if (response.status === 404) {
        setRegionMessage("服务端尚未提供复核接口（T10），本次框选未提交。", "error");
        return;
      }
      if (!response.ok) throw new Error(data.message || data.error || "提交失败");
      setRegionMessage("已提交，等待算法在该区域重新解析。", "ok");
    } catch (error) {
      setRegionMessage(error.message || "提交失败，请稍后重试。", "error");
    }
  }
