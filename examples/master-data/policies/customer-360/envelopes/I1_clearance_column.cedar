// I1 envelope (User, read or describe, Column): at most the columns the
// principal's clearance allows.
@id("I1.column")
permit (principal, action, resource)
when { resource.classification <= principal.clearance };
