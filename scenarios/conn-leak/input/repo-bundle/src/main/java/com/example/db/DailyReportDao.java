package com.example.db;

import javax.sql.DataSource;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;

public class DailyReportDao {
    private final DataSource dataSource;

    public DailyReportDao(DataSource dataSource) {
        this.dataSource = dataSource;
    }

    // 缺陷点：从连接池获取连接后，未在 finally 中关闭，异常路径泄漏连接
    public long getYesterdayOrderCount() throws SQLException {
        Connection conn = dataSource.getConnection();
        PreparedStatement stmt = conn.prepareStatement(
            "SELECT COUNT(*) FROM orders WHERE create_time >= CURDATE() - INTERVAL 1 DAY");
        ResultSet rs = stmt.executeQuery();
        long count = 0;
        if (rs.next()) {
            count = rs.getLong(1);
        }
        rs.close();
        stmt.close();
        // BUG: conn.close() 缺失；若 rs.next()/executeQuery() 抛异常，连接直接泄漏
        conn.close();
        return count;
    }
}
